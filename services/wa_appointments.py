"""Owner-confirmed appointment reminders with independent opt-in and live template checks."""
import hashlib
import json
import re

import requests
from fastapi import HTTPException
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from core.utils import get_crm_timezone
from models import (InboxMessage as Message, InteractionModel as Booking,
                    WhatsAppAppointmentConsent as Consent, WhatsAppInboxEvent as Event,
                    WhatsAppInboxReply as Reply)
from services import wa_replies as wa
from services.audit import record_audit_event
from services.modules import is_module_enabled


def approved(row, allowed):
    """Only the configured body-only utility templates with date and time, in that order."""
    if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in allowed
            or row.get("status") != "APPROVED" or row.get("category") != "UTILITY"
            or not isinstance(row.get("name"), str) or not re.fullmatch(r"[a-z0-9_]{1,512}", row["name"])
            or not isinstance(row.get("language"), str)
            or not re.fullmatch(r"[a-z]{2,3}(?:_[A-Z]{2})?", row["language"])):
        return None
    parts = row.get("components")
    if (not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict)
            or parts[0].get("type") != "BODY"):
        return None
    body = parts[0].get("text")
    if (not isinstance(body, str) or len(body) > 1024 or re.search(r"[\x00\ud800-\udfff]", body)
            or not re.fullmatch(r"[^{}]*\{\{1\}\}[^{}]*\{\{2\}\}[^{}]*", body)):
        return None
    item = dict(id=row["id"], name=row["name"], language=row["language"], body=body)
    item["revision"] = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
    return item


def catalog(cfg):
    url = f"https://graph.facebook.com/{cfg['version']}/{cfg['waba_id']}/message_templates"
    params = dict(fields="id,name,status,category,language,components", limit=100)
    items = {}
    try:
        for _ in range(5):
            response = requests.get(url, headers={"Authorization": "Bearer " + cfg["token"]},
                                    params=params.copy(), timeout=(3, 6), allow_redirects=False)
            if response.status_code != 200:
                raise ValueError()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("data"), list) or "error" in data:
                raise ValueError()
            for row in data["data"]:
                item = approved(row, cfg["appointment_templates"])
                if item:
                    items[item["id"]] = item
            paging = data.get("paging", {})
            if not isinstance(paging, dict):
                raise ValueError()
            if not paging.get("next") or len(items) == len(cfg["appointment_templates"]):
                break
            # Only the opaque cursor is reusable. Never follow a returned URL with credentials.
            after = paging["cursors"]["after"]
            if not isinstance(after, str) or not 1 <= len(after) <= 4096:
                raise ValueError()
            params["after"] = after
    except (ValueError, TypeError, KeyError, RecursionError, requests.RequestException):
        raise HTTPException(503, "Could not verify approved templates") from None
    return items


def context(db, user, thread_id, reply_to, last_id, *, lock=False):
    cfg, thread, event = wa.snapshot(db, user, thread_id, reply_to, last_id, lock=lock)
    if (not cfg["appointment_templates"] or not user.is_active or user.is_superadmin
            or not user.tenant.is_active or not is_module_enabled(db, user.tenant_id, "CORE")):
        raise HTTPException(403)
    if ((event.sender_id or event.phone) not in cfg["allowed"] or wa.blocked(db, event)
            or not wa.active_contact(db, thread)):
        raise HTTPException(409, "Unavailable recipient")
    tenant = user.tenant_id
    # An unresolved message or a second contact sharing an address requires human review.
    identities = []
    if event.phone:
        identities.append(Event.phone == event.phone)
    if event.sender_id:
        identities.append(Event.sender_id == event.sender_id)
    match = and_(Message.tenant_id == tenant, Message.request_key == Event.message_key)
    sources = db.query(Event).outerjoin(Message, match).filter(
        Event.tenant_id == tenant, Event.binding == event.binding, or_(*identities))
    if sources.filter(or_(Event.message_key.is_(None), Message.thread_id != thread.id)).first():
        raise HTTPException(409, "Review sender identity")
    # A grant follows the exact reviewed identity on this thread, never a CRM phone lookup.
    consent = db.query(Consent).join(Event, and_(
        Event.tenant_id == tenant, Consent.incoming_key == Event.message_key)).join(Message, match).filter(
        Consent.tenant_id == tenant, Event.binding == event.binding, Event.sender_id == event.sender_id,
        Event.phone == event.phone, Message.thread_id == thread.id).order_by(Consent.id.desc()).first()
    return cfg, thread, event, consent


def record(db, user, thread_id, data):
    if not data.confirm:
        raise HTTPException(403)
    _, _, event, previous = context(db, user, thread_id, data.reply_to, data.last_id, lock=True)
    if previous:
        raise HTTPException(409, "Already recorded")
    now = wa.now()
    if data.granted_on > now.astimezone(get_crm_timezone()).date():
        raise HTTPException(422, "Future consent date")
    evidence = Consent(tenant_id=user.tenant_id, incoming_key=event.message_key, actor_id=user.id,
                       granted_on=data.granted_on, recorded=now, source=data.source, reference=data.reference)
    try:
        db.add(evidence)
        db.flush()
        record_audit_event(db, "WA_APPOINTMENT_OPT_IN", Consent.__tablename__, "SUCCESS", actor=user,
                           resource_id=str(evidence.id), details={"source": data.source}, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Already recorded")
    return {"id": thread_id, "recorded": True}


def upcoming(db, thread):
    tenant = thread.tenant_id
    booked = db.query(Reply.appointment_id).filter(Reply.tenant_id == tenant, Reply.appointment_id.isnot(None))
    return db.query(Booking).filter(
        Booking.tenant_id == tenant, Booking.customer_id == thread.customer_id, Booking.lead_id == thread.lead_id,
        Booking.next_follow_up_type == "MEETING", Booking.interaction_type == "MEETING",
        Booking.outcome.in_(("FOLLOW_UP_REQUIRED", "RESCHEDULED")), Booking.next_follow_up_at > wa.now(),
        ~Booking.id.in_(booked)).order_by(Booking.next_follow_up_at, Booking.id)


def slot(item):
    local = wa.utc(item.next_follow_up_at).astimezone(get_crm_timezone())
    return dict(id=item.id, scheduled_at=local.isoformat(), date=local.date().isoformat(),
                time=local.strftime("%H:%M %Z"))


def preview(db, user, thread_id, reply_to, last_id):
    cfg, thread, _, consent = context(db, user, thread_id, reply_to, last_id)
    if not consent:
        return dict(consent=None)
    appointments = [slot(item) for item in upcoming(db, thread).limit(30)]
    granted = dict(source=consent.source, granted_on=consent.granted_on)
    db.rollback()  # End the database read before the provider lookup.
    templates = list(catalog(cfg).values()) if appointments else []
    return dict(consent=granted, appointments=appointments, templates=templates)


def send(db, user, thread_id, data):
    if not data.confirm:
        raise HTTPException(403)
    cfg, thread, _, consent = context(db, user, thread_id, data.reply_to, data.last_id)
    if (not consent or data.template_id not in cfg["appointment_templates"]
            or not upcoming(db, thread).filter(Booking.id == data.appointment_id).first()):
        raise HTTPException(409, "Reminder unavailable")
    db.rollback()
    template = catalog(cfg).get(data.template_id)
    if not template or template["revision"] != data.revision:
        raise HTTPException(409, "Review the approved template again")

    # The business, destination, consent and appointment can all change during a lookup.
    fresh, thread, event, consent = context(db, user, thread_id, data.reply_to, data.last_id, lock=True)
    if not consent or fresh != cfg:
        raise HTTPException(409, "Review recipient again")
    appointment = upcoming(db, thread).filter(Booking.id == data.appointment_id).with_for_update().first()
    if not appointment or slot(appointment)["scheduled_at"] != data.scheduled_at:
        raise HTTPException(409, "Review appointment again")
    when = slot(appointment)
    body = template["body"].replace("{{1}}", when["date"]).replace("{{2}}", when["time"])
    params = [dict(type="text", text=when[key]) for key in ("date", "time")]
    payload = dict(type="template", template=dict(name=template["name"], language={"code": template["language"]},
                                                  components=[dict(type="body", parameters=params)]))
    return wa.reserve_and_submit(db, user, thread, event, fresh, body, payload, consent_id=consent.id,
                                 appointment_id=appointment.id, template_id=template["id"],
                                 template_name=template["name"], template_language=template["language"])
