"""Review inbound texts and confirm replies or appointment reminders."""
import os
import re
from datetime import date, datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import (CustomerModel, LeadModel, TenantModel, UserModel, InboxThread,
                    InboxMessage, WhatsAppInboxEvent as Event)
from services import wa_webhook, wa_replies, wa_appointments
from services.wa_webhook import bindings, scope_key
from services.audit import record_audit_event
from services.modules import is_module_enabled

router = APIRouter(prefix="/api/inbox/whatsapp")
owner = require_roles("OWNER_ADMIN")
review = [Depends(require_module("CORE")), Depends(verify_csrf)]


@router.get("/webhook")
def verify(request: Request):
    return wa_webhook.handshake(request, os.environ["WA_INBOX_VERIFY_TOKEN"] if bindings() else "")


async def authenticated_event(request: Request):
    return await wa_webhook.signed_body(request, os.environ["WA_INBOX_APP_SECRET"] if bindings() else "")


def parse_text(msg):
    if "group_id" in msg or msg.get("type") != "text" or not wa_webhook.valid_id(msg.get("id")):
        return None
    payload = msg.get("text")
    body = payload.get("body") if isinstance(payload, dict) else None
    if (not isinstance(body, str) or not body.strip() or len(body) > 4096
            or re.search(r"[\x00\ud800-\udfff]", body)):
        return None
    # A username can hide the phone. A scoped ID is not a directory contact ID.
    sender, phone = msg.get("from_user_id"), msg.get("from")
    if sender is not None and (not wa_webhook.valid_id(sender) or len(sender) > 256):
        return None
    if phone is not None and (not isinstance(phone, str) or not re.fullmatch(r"[1-9][0-9]{6,14}", phone)):
        return None
    if not (sender or phone):
        return None
    raw = msg.get("timestamp")
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,10}", raw):
        return None
    created = datetime.fromtimestamp(int(raw), timezone.utc)
    if (created - datetime.now(timezone.utc)).total_seconds() > 60:
        return None
    return dict(provider_id=msg["id"], sender_id=sender, phone=phone, body=body, created=created)


@router.post("/webhook")
def webhook(data: dict = Depends(authenticated_event), db: Session = Depends(get_db)):
    routes = {pair: (tid, origin) for tid, (pair, origin) in wa_webhook.inbox_routes().items()}
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    for entry in wa_webhook.objects(data, "entry"):
        for change in wa_webhook.objects(entry, "changes"):
            value = change.get("value")
            if (change.get("field") != "messages" or not isinstance(value, dict)
                    or "group_id" in value or value.get("messaging_product") != "whatsapp"):
                continue
            meta = value.get("metadata")
            if not isinstance(meta, dict):
                continue
            pair = (entry.get("id"), meta.get("phone_number_id"))
            if not all(isinstance(key, str) for key in pair):
                continue
            tid, test_from = routes.get(pair, (None, None))
            if not tid or not is_module_enabled(db, tid, "CORE"):
                continue
            if not db.query(TenantModel.id).filter_by(id=tid, is_active=True).first():
                continue
            for msg in wa_webhook.objects(value, "messages"):
                if test_from is not None and msg.get("from") != test_from:
                    continue
                fields = parse_text(msg)
                if fields:
                    saved = db.scalar(insert(Event).values(tenant_id=tid, binding=scope_key(pair), **fields)
                                      .on_conflict_do_nothing(index_elements=["binding", "provider_id"])
                                      .returning(Event.id))
                    if saved is not None:
                        wa_replies.receive_stop(db, tid, scope_key(pair), fields)
            if test_from is not None:
                continue
            for status in wa_webhook.objects(value, "statuses"):
                wa_replies.receipt(db, tid, scope_key(pair), status)
    db.commit()
    return {"ok": True}


def queue(db, tid, pair):
    return db.query(Event).filter_by(tenant_id=tid, binding=scope_key(pair), message_key=None)


@router.get("/pending", dependencies=review)
def pending(response: Response, before: int | None = Query(None, gt=0, le=2147483647),
            summary: bool = False, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    pair = bindings().get(user.tenant_id)
    if not pair:
        return {"enabled": False}
    q = queue(db, user.tenant_id, pair)
    if summary:
        return {"enabled": True, "count": q.count()}
    if before:
        q = q.filter(Event.id < before)
    rows = q.order_by(Event.id.desc()).limit(21).all()
    return dict(enabled=True, more=len(rows) > 20, items=[
        dict(id=e.id, phone=e.phone, sender_hint=e.sender_id[-6:] if e.sender_id else None,
             body=e.body, created=e.created.replace(tzinfo=timezone.utc) if e.created.tzinfo is None else e.created)
        for e in rows[:20]])


class Withdrawal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool


@router.post("/pending/{event_id}/stop", dependencies=review)
def stop_pending(event_id: int, data: Withdrawal, user: UserModel = Depends(owner),
                 db: Session = Depends(get_db)):
    # A withdrawal may arrive before any link or when outbound credentials are disabled.
    pair = bindings().get(user.tenant_id)
    if not data.confirm:
        raise HTTPException(403)
    if not pair or not 0 < event_id <= 2147483647:
        raise HTTPException(404)
    event = queue(db, user.tenant_id, pair).filter(Event.id == event_id).with_for_update().first()
    if not event:
        raise HTTPException(404)
    if not wa_replies.blocked(db, event):
        wa_replies.suppress(db, user.tenant_id, event.binding, event.sender_id, event.phone)
        record_audit_event(db, "WA_INBOX_STOP", "wa_inbox_events", "SUCCESS", actor=user,
                           resource_id=str(event.id), commit=False)
        db.commit()
    return {"blocked": True}


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["customer", "lead"]
    contact_id: int = Field(gt=0, le=2147483647, strict=True)
    code: str = Field(min_length=1, max_length=100)
    confirm: StrictBool


@router.post("/pending/{event_id}/link", dependencies=review)
def link(event_id: int, data: Link, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    tid = user.tenant_id
    pair = bindings().get(tid)
    if not pair or not data.confirm:
        raise HTTPException(403)
    if not 0 < event_id <= 2147483647:
        raise HTTPException(404)
    event = db.query(Event).filter_by(tenant_id=tid, binding=scope_key(pair), id=event_id).with_for_update().first()
    if not event:
        raise HTTPException(404)
    customer = data.kind == "customer"
    model = CustomerModel if customer else LeadModel
    person = db.query(model).filter_by(tenant_id=tid, id=data.contact_id).with_for_update().first()
    if not person:
        raise HTTPException(404)
    if customer:
        valid = person.status == "ACTIVE" and person.customer_number == data.code
    else:
        valid = (person.stage not in ("LOST", "CONVERTED") and not person.converted_customer_id
                 and person.lead_number == data.code)
    if not valid:
        raise HTTPException(409, "Review contact again")
    field = data.kind + "_id"
    match = dict(tenant_id=tid, channel="whatsapp", **{field: person.id})
    thread = db.query(InboxThread).filter_by(**match).with_for_update().first()
    if event.message_key:
        if thread and db.query(InboxMessage.id).filter_by(
                tenant_id=tid, request_key=event.message_key, thread_id=thread.id).first():
            return {"id": thread.id}
        raise HTTPException(409, "Already linked")
    if not thread:
        thread = InboxThread(**match)
        db.add(thread)
    thread.state = "pending"
    thread.updated = datetime.now(timezone.utc)
    try:
        db.flush()
        key, thread_id = str(uuid4()), thread.id
        db.add(InboxMessage(tenant_id=tid, thread_id=thread_id, author_id=user.id, direction="incoming",
                            created=event.created, request_key=key, body=event.body))
        db.flush()
        # Also guard engines where SELECT FOR UPDATE is a no-op.
        changed = queue(db, tid, pair).filter_by(id=event.id).update(
            {"message_key": key, "body": None}, synchronize_session=False)
        if changed != 1:
            raise HTTPException(409, "Already linked")
        record_audit_event(db, "WA_INBOX_LINK", "wa_inbox_events", "SUCCESS", actor=user,
                           resource_id=str(event.id), commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Refresh conversation")
    return {"id": thread_id}


operator = require_roles("OWNER_ADMIN", "CREDIT_ADVISOR", "SALES_AGENT", "OPERATIONS_OFFICER")


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reply_to: int = Field(gt=0, le=2147483647, strict=True)
    last_id: int = Field(gt=0, le=2147483647, strict=True)
    confirm: StrictBool


class ReplyText(Confirm):
    body: str = Field(min_length=1, max_length=3000)

    @field_validator("body")
    @classmethod
    def valid_text(cls, value):
        if "\x00" in value:
            raise ValueError("Invalid text")
        return value


@router.post("/threads/{thread_id}/reply", dependencies=review)
def reply(thread_id: int, data: ReplyText, response: Response, user: UserModel = Depends(operator),
          db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return wa_replies.send(db, user, thread_id, data)


@router.post("/threads/{thread_id}/stop", dependencies=review)
def stop(thread_id: int, data: Confirm, user: UserModel = Depends(operator), db: Session = Depends(get_db)):
    return wa_replies.stop(db, user, thread_id, data)


class AppointmentConsent(Confirm):
    scope: Literal["appointment_reminders"]
    source: Literal["form", "signed", "whatsapp"]
    reference: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{3,63}$")
    granted_on: date

    @field_validator("granted_on", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("Use an ISO date")
        return value


class AppointmentReminder(Confirm):
    appointment_id: int = Field(gt=0, le=2147483647, strict=True)
    scheduled_at: str = Field(min_length=16, max_length=40)
    template_id: str = Field(pattern=r"^[0-9]{1,32}$")
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("/threads/{thread_id}/reminders", dependencies=review)
def reminders(thread_id: int, response: Response, reply_to: int = Query(gt=0, le=2147483647),
              last_id: int = Query(gt=0, le=2147483647), user: UserModel = Depends(owner),
              db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return wa_appointments.preview(db, user, thread_id, reply_to, last_id)


@router.post("/threads/{thread_id}/reminders/consent", dependencies=review)
def grant(thread_id: int, data: AppointmentConsent, response: Response, user: UserModel = Depends(owner),
          db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return wa_appointments.record(db, user, thread_id, data)


@router.post("/threads/{thread_id}/reminders", dependencies=review)
def remind(thread_id: int, data: AppointmentReminder, response: Response, user: UserModel = Depends(owner),
           db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return wa_appointments.send(db, user, thread_id, data)
