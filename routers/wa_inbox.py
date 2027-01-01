"""Review inbound texts and confirm replies or appointment reminders."""
import os
import re
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import BackgroundTasks, APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, field_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import (CustomerModel, LeadModel, TenantModel, UserModel, InboxThread,
                    InboxMessage, WhatsAppContactLink, WhatsAppInboxEvent as Event,
                    WhatsAppPendingReply as Pending)
from schemas.core_crm import CustomerCreateRequest
from routers.customers import stage_customer
from services import wa_actions, wa_files, wa_media, wa_live, wa_pending, wa_contacts, wa_webhook, wa_replies, wa_appointments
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
def webhook(data: dict = Depends(authenticated_event), db: Session = Depends(get_db),
            background: BackgroundTasks = None):
    routes = {pair: (tid, origin) for tid, (pair, origin) in wa_webhook.inbox_routes().items()}
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    changed = set()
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
            tid, pilot = routes.get(pair, (None, None))
            if not tid or not is_module_enabled(db, tid, "CORE"):
                continue
            if not db.query(TenantModel.id).filter_by(id=tid, is_active=True).first():
                continue
            for msg in wa_webhook.objects(value, "messages"):
                if pilot and pilot.operator and msg.get("type") == "reaction":
                    fields = parse_text(dict(msg, type="text", text={"body": "reaction"}))
                    if fields and fields["phone"] in pilot.senders and wa_actions.receive(
                            db, tid, scope_key(pair), fields, msg.get("reaction")):
                        changed.add((tid, scope_key(pair)))
                    continue
                attachment = wa_media.incoming(msg) if pilot and pilot.operator else None
                if attachment:
                    meta_file, caption = attachment
                    label = wa_media.LABELS[meta_file["kind"]]
                    fields = parse_text(dict(msg, type="text", text={"body":caption or label}))
                else:
                    fields = parse_text(msg)
                if fields and (not pilot or fields["phone"] in pilot.senders):
                    saved = db.scalar(insert(Event).values(tenant_id=tid, binding=scope_key(pair), **fields)
                                      .on_conflict_do_nothing(index_elements=["binding", "provider_id"])
                                      .returning(Event.id))
                    if saved is not None:
                        wa_replies.receive_stop(db, tid, scope_key(pair), fields)
                        event = db.get(Event, saved)
                        if attachment:
                            key = wa_media.add(db, event, "in:"+str(saved), **meta_file)
                            if background is not None:
                                background.add_task(wa_media.cache_incoming, db.get_bind(), tid, key)
                        wa_contacts.route_incoming(db, event)
                        if pilot:
                            changed.add((tid, scope_key(pair)))
            for status in wa_webhook.objects(value, "statuses"):
                if pilot and (not isinstance(status.get("recipient_id"), str)
                              or status["recipient_id"] not in pilot.recipients):
                    continue
                if wa_replies.receipt(db, tid, scope_key(pair), status, pilot=pilot) and pilot:
                    changed.add((tid, scope_key(pair)))
    db.commit()
    for scope in changed:
        wa_live.publish(scope)
    return {"ok": True}


def live_scope(user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    cfg = wa_replies.configuration(user)
    if not cfg or not cfg.get("pilot"):
        raise HTTPException(403)
    scope = (user.tenant_id, cfg["binding"])
    db.close()  # Release the authentication transaction before waiting.
    return scope


@router.get("/changes", dependencies=review)
async def changes(request: Request, response: Response, scope=Depends(live_scope),
                  after: str = Query(..., pattern=r"^[0-9a-f]{32}$")):
    response.headers["Cache-Control"] = "no-store"
    return {"cursor": await wa_live.wait(scope, after, request)}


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
    cfg = wa_replies.configuration(user)
    grouped = bool(cfg and cfg.get("pilot"))
    if grouped:
        ids = q.with_entities(func.max(Event.id)).group_by(Event.phone, Event.sender_id)
        q = q.filter(Event.id.in_(ids))
    if summary:
        # Snapshot before counting so an arrival during the query wakes the next wait.
        live = {"grouped": True, "cursor": wa_live.version((user.tenant_id, cfg["binding"]))} if grouped else {}
        if grouped:
            # The restricted pilot has a bounded recipient list. No addresses or bodies in alerts.
            latest = [row[0] for row in q.with_entities(Event.id).all()]
            return {"enabled": True, "count": len(latest), "latest_ids": latest, **live}
        return {"enabled": True, "count": q.count()}
    if before:
        q = q.filter(Event.id < before)
    rows = q.order_by(Event.id.desc()).limit(21).all()
    previews = {}
    if grouped and rows:
        # Pending conversations stay private. Only the authorized operator sees a reply preview.
        replies = db.query(Pending).filter_by(tenant_id=user.tenant_id, binding=cfg["binding"])
        latest = replies.with_entities(func.max(Pending.id)).filter(
            Pending.event_id.in_([e.id for e in rows[:20]])).group_by(Pending.event_id)
        for reply in replies.filter(Pending.id.in_(latest)):
            previews[reply.event_id] = dict(preview=reply.body[:140], answered=reply.state in (
                "accepted", "sent", "delivered", "read"), updated=wa_replies.utc(reply.created))
    return dict(enabled=True, more=len(rows) > 20, **({"grouped": True} if grouped else {}), items=[
        dict(id=e.id, phone=e.phone, **previews.get(e.id, {}), sender_hint=e.sender_id[-6:] if e.sender_id else None,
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
    for prior in wa_contacts.matches(db, event):
        wa_contacts.remove(db, prior, user)
    if not wa_replies.blocked(db, event):
        wa_replies.suppress(db, user.tenant_id, event.binding, event.sender_id, event.phone)
        record_audit_event(db, "WA_INBOX_STOP", "wa_inbox_events", "SUCCESS", actor=user,
                           resource_id=str(event.id), commit=False)
    db.commit()
    return {"blocked": True}


class History(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_ids: list[int] = Field(min_length=1)
    last_reply: int = Field(ge=0)


class PendingText(Withdrawal):
    body: str = Field(min_length=1, max_length=3000)
    history: History

    @field_validator("body")
    @classmethod
    def validate_body(cls, value):
        if not value.strip() or "\x00" in value:
            raise ValueError("Invalid message")
        return value.strip()


def pending_event(db, user, event_id):
    pair = bindings().get(user.tenant_id)
    if not pair or not 0 < event_id <= 2147483647:
        raise HTTPException(404)
    row = queue(db, user.tenant_id, pair).filter_by(id=event_id).first()
    if not row:
        raise HTTPException(404)
    return row


@router.get("/pending/{event_id}/chat", dependencies=review)
def private_chat(event_id: int, response: Response, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    cfg = wa_replies.configuration(user)
    if not cfg or not cfg.get("pilot"):
        raise HTTPException(403)
    return wa_pending.detail(db, user, pending_event(db, user, event_id))


@router.post("/pending/{event_id}/reply", dependencies=review)
def private_reply(event_id: int, data: PendingText, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    return wa_pending.send(db, user, pending_event(db, user, event_id), data)


class Link(BaseModel):
    history: History | None = None
    model_config = ConfigDict(extra="forbid")
    kind: Literal["customer", "lead"]
    contact_id: int = Field(gt=0, le=2147483647, strict=True)
    code: str = Field(min_length=1, max_length=100)
    confirm: StrictBool
    remember: StrictBool = False


@router.post("/pending/{event_id}/link", dependencies=review)
def link(event_id: int, data: Link, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    tid = user.tenant_id
    pair = bindings().get(tid)
    if not pair or not data.confirm:
        raise HTTPException(403)
    if not 0 < event_id <= 2147483647:
        raise HTTPException(404)
    source = db.query(Event).filter_by(tenant_id=tid, binding=scope_key(pair), id=event_id)
    event = (source if data.history else source.with_for_update()).first()
    if not event:
        raise HTTPException(404)
    batch = wa_pending.link_batch(db, event, data.history, user) if not event.message_key else None
    existing = wa_contacts.matches(db, event)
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
    return finish_link(db, batch, thread, person, user, data.remember, existing)


def finish_link(db, batch, thread, person, user, remember, existing):
    try:
        result = wa_pending.publish(db, batch, thread, person, user, remember, existing)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Refresh conversation")


class NewContact(BaseModel):
    history: History | None = None
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    first_name: str = Field(min_length=1, max_length=50, pattern=r"^[^\x00]+$")
    last_name: str = Field(min_length=1, max_length=75, pattern=r"^[^\x00]+$")
    email: EmailStr | None = Field(default=None, max_length=255)
    confirm: StrictBool
    remember: StrictBool = False


@router.post("/pending/{event_id}/customer", dependencies=review)
def create_from_message(event_id: int, data: NewContact, request: Request,
                        user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    tid = user.tenant_id
    pair = bindings().get(tid)
    if not pair or not data.confirm:
        raise HTTPException(403)
    if not 0 < event_id <= 2147483647:
        raise HTTPException(404)
    source = queue(db, tid, pair).filter_by(id=event_id)
    event = (source if data.history else source.with_for_update()).first()
    if not event:
        raise HTTPException(404)
    if not wa_contacts.numbers(event.phone):
        raise HTTPException(422, "A visible phone number is required")
    batch = wa_pending.link_batch(db, event, data.history, user) if not event.message_key else None
    existing = wa_contacts.matches(db, event)
    customers, leads = wa_contacts.contacts(db, event)
    if existing or customers.first() or leads.first() or (data.email and db.query(LeadModel.id).filter_by(
            tenant_id=tid, email=data.email.lower(), converted_customer_id=None).first()):
        raise HTTPException(409, "Review existing contact")
    payload = CustomerCreateRequest(first_name=data.first_name, last_name=data.last_name,
                                    phone_primary="+" + event.phone, email=data.email)
    try:
        person = stage_customer(payload, request, True, user, db)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Refresh directory")
    thread = InboxThread(tenant_id=tid, customer_id=person.id, channel="whatsapp")
    db.add(thread)
    return finish_link(db, batch, thread, person, user, data.remember, existing)


class Forget(Withdrawal):
    source_key: str = Field(min_length=36, max_length=36)


@router.post("/threads/{thread_id}/forget", dependencies=review)
def forget(thread_id: int, data: Forget, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    if not data.confirm:
        raise HTTPException(403)
    if not 0 < thread_id <= 2147483647:
        raise HTTPException(404)
    link = db.query(WhatsAppContactLink).filter_by(
        tenant_id=user.tenant_id, thread_id=thread_id, source_key=data.source_key).with_for_update().first()
    if not link:
        raise HTTPException(404)
    wa_contacts.remove(db, link, user)
    db.commit()
    return {"remembered": False}


operator = require_roles("OWNER_ADMIN", "CREDIT_ADVISOR", "SALES_AGENT", "OPERATIONS_OFFICER")


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reply_to: int = Field(gt=0, le=2147483647, strict=True)
    last_id: int = Field(gt=0, le=2147483647, strict=True)
    confirm: StrictBool


class ReplyText(Confirm):
    chat: StrictBool = False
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


class ChatAction(Confirm):
    message_id: int = Field(gt=0, le=2147483647, strict=True)
    emoji: Literal["👍", "❤️", "😂", "😮", "😢", "🙏"] | None = None
    body: str | None = Field(default=None, min_length=1, max_length=3000, pattern=r"^[^\x00]+$")


@router.post("/threads/{thread_id}/action", dependencies=review)
def chat_action(thread_id: int, data: ChatAction, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    if bool(data.body) == bool(data.emoji):
        raise HTTPException(422)
    return wa_actions.send(db, user, thread_id, data)


@router.post("/threads/{thread_id}/retry", dependencies=review)
def chat_retry(thread_id: int, data: Confirm, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    return wa_actions.retry(db, user, thread_id, data)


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


class MediaFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f/\\]+$")
    voice: StrictBool = False


class LinkedFile(Confirm, MediaFile):
    pass


class PrivateFile(Withdrawal, MediaFile):
    history: History


class SendPDF(Confirm):
    quote_id: int = Field(gt=0, le=2147483647, strict=True)
    version: str = Field(pattern="^[a-f0-9]{64}$")


async def upload_body(request: Request, user: UserModel = Depends(owner)):
    # Bound the raw stream even when a client omits Content-Length. Never spool a multipart body.
    wa_media.config(user)
    from urllib.parse import unquote
    try:
        model = PrivateFile if "/pending/" in request.url.path else LinkedFile
        meta = model.model_validate_json(unquote(request.headers["X-Inbox-File"]))
    except (ValueError, KeyError):
        raise HTTPException(422, "Invalid attachment") from None
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > wa_files.LIMIT:
            raise HTTPException(413)
        buf.extend(chunk)
    wa_files.size(buf)
    return meta, bytes(buf)


@router.post("/threads/{key}/media", dependencies=review)
@router.post("/pending/{key}/media", dependencies=review)
def send_media(key: int, data=Depends(upload_body), user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    if not 0 < key <= 2147483647:
        raise HTTPException(404)
    return wa_media.send(db, user, key, *data)


@router.get("/media/{key}", dependencies=review)
def read_media(key: str, preview: bool = False, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    if not re.fullmatch("[a-f0-9-]{36}", key):
        raise HTTPException(404)
    item = wa_media.materialize(db, user, key)
    content, mime = item.content, item.mime
    if preview and item.kind == "image":
        content, mime = wa_files.thumbnail(content), "image/jpeg"
    elif preview and item.kind == "document" and mime != "application/pdf":
        content = wa_files.office(content, item.filename.rsplit(".",1)[-1]).encode()
        mime = "text/plain"
    elif preview and mime == "audio/ogg":
        content = wa_files.convert(content, "ogg", "m4a")
        mime = "audio/mp4"
    return Response(content, media_type=mime, headers={"Content-Disposition":"attachment",
                    "Cache-Control":"private, no-store", "Content-Security-Policy":"default-src 'none'; sandbox",
                    "Cross-Origin-Resource-Policy":"same-origin"})


commerce_review = review + [Depends(require_module("COMMERCE"))]


@router.get("/threads/{thread_id}/quotes", dependencies=commerce_review)
def list_pdfs(thread_id: int, response: Response,
              reply_to: int = Query(gt=0, le=2147483647), last_id: int = Query(gt=0, le=2147483647),
              quote_id: int | None = Query(None, gt=0, le=2147483647),
              user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    data = Confirm(reply_to=reply_to, last_id=last_id, confirm=True)
    _, thread, _ = wa_media.checked(db, user, thread_id, data)
    response.headers["Cache-Control"] = "private, no-store"
    if quote_id:
        q, tag = wa_media.quote_data(db, user, thread, quote_id)
        file = wa_media.pdf(user, q)
        return Response(file.data, media_type=file.mime, headers={"Cache-Control":"private, no-store",
                        "X-Quote-Version":tag, "Content-Disposition":"attachment"})
    model = wa_media.Quote
    return dict(items=[dict(id=q.id, number=q.quote_number, amount=str(q.total_amount), status=q.status)
                       for q in wa_media.quotes(db, thread).order_by(model.id.desc()).limit(100)])


@router.post("/threads/{thread_id}/quotes", dependencies=commerce_review)
def send_pdf(thread_id: int, data: SendPDF, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    return wa_media.send(db, user, thread_id, data)


@router.get("/health", dependencies=[Depends(require_module("CORE"))])
def pilot_health(response: Response, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    from services.wa_health import report
    response.headers["Cache-Control"] = "private, no-store"
    return report(db, user) or {"status": "off", "attempts": [], "checks": []}
