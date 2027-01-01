"""Private, exact-sender chats. Never infer a customer or a destination from the directory."""
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from models import (WhatsAppInboxEvent as Event, WhatsAppPendingReply as Pending,
                    WhatsAppInboxReply as Reply, InboxMessage as Message)
from services import wa_replies as wa, wa_contacts, wa_errors
from services.audit import record_audit_event


def history(db, event, lock=False):
    source = db.query(Event).filter_by(tenant_id=event.tenant_id, binding=event.binding,
        phone=event.phone, sender_id=event.sender_id, message_key=None).order_by(Event.id)
    if lock:
        source = source.with_for_update()
    events = source.populate_existing().all()
    if not events or event.id not in {e.id for e in events}:
        raise HTTPException(409, "Review conversation again")
    sent = db.query(Pending).filter_by(tenant_id=event.tenant_id, binding=event.binding).filter(
        Pending.event_id.in_([e.id for e in events])).order_by(Pending.id)
    return events, (sent.with_for_update() if lock else sent).all()


def snapshot(events, sent):
    return dict(event_ids=[e.id for e in events], last_reply=sent[-1].id if sent else 0)


def source_event(events):
    return max(events, key=lambda e: (wa.utc(e.created), e.id))


def reason(db, cfg, events, sent):
    event = source_event(events)
    if not cfg or not cfg.get("pilot") or cfg["binding"] != event.binding or event.phone not in cfg["allowed"]:
        return "not_allowed"
    if wa.blocked(db, event):
        return "blocked"
    if db.query(Event.id).filter_by(tenant_id=event.tenant_id, binding=event.binding).filter(
            wa.identity(event), or_(Event.phone.is_distinct_from(event.phone),
                                    Event.sender_id.is_distinct_from(event.sender_id))).first():
        return "ambiguous"
    if not timedelta(0) <= wa.now() - wa.utc(event.created) < timedelta(hours=24):
        return "expired"
    if sent and sent[-1].state in ("pending", "unknown"):
        return "unconfirmed"
    return None


def detail(db, user, event):
    events, sent = history(db, event)
    latest = source_event(events)
    from services.wa_media import lookup
    media = lookup(db, user, ["in:"+str(e.id) for e in events] + [m.outgoing_key for m in sent])
    rows = [dict(**media.get("in:"+str(e.id), {}), body=e.body, created=wa.utc(e.created), direction="incoming") for e in events]
    rows.extend(dict(**media.get(m.outgoing_key, {}), body=m.body, created=wa.utc(m.created), direction="outgoing",
                     delivery=wa.display_state(m.state, m.created), **wa_errors.diagnostic(m.state, m.meta_error_code)) for m in sent)
    rows.sort(key=lambda m: m["created"])
    return dict(**snapshot(events, sent), messages=rows, phone=latest.phone,
                until=wa.utc(latest.created) + timedelta(hours=24),
                reason=reason(db, wa.configuration(user), events, sent))


def send(db, user, event, data, *, media=None, content=None, label=None):
    cfg = wa.configuration(user)
    if not data.confirm or not cfg or not cfg.get("pilot"):
        raise HTTPException(403)
    events, sent = history(db, event, lock=True)
    if data.history.model_dump() != snapshot(events, sent) or reason(db, cfg, events, sent):
        raise HTTPException(409, "Review pending messages")
    latest = source_event(events)
    key = str(uuid4())
    if media:
        from services.wa_media import reserve
        reserve(db, latest, key, media)
    attempt = Pending(tenant_id=user.tenant_id, author_id=user.id, binding=latest.binding,
                      event_id=latest.id, previous=data.history.last_reply, body=label or data.body,
                      outgoing_key=key, created=wa.now(), state="pending")
    try:
        db.add(attempt)
        db.flush()
        record_audit_event(db, "WA_PENDING_REPLY", "wa_pending_replies", "SUCCESS", actor=user,
                           resource_id=attempt.id, details={"stage":"reserved"}, commit=False)
        payload = dict(messaging_product="whatsapp", recipient_type="individual", to=latest.phone,
                       biz_opaque_callback_data=key, **(content or dict(
                           type="text", text=dict(body=data.body, preview_url=False))))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Already submitted")
    state, mid, code = wa.submit(cfg, payload)
    item = db.query(Pending).filter_by(binding=cfg["binding"], outgoing_key=key,
        tenant_id=user.tenant_id).populate_existing().with_for_update().first()
    if not item:
        return {"state": state, **wa_errors.diagnostic(state, code)}  # A signed receipt and a confirmed link arrived first.
    if item.state == "pending":
        item.state, item.provider_id, item.meta_error_code = state, mid, code
    result = {"state": item.state, **wa_errors.diagnostic(item.state, item.meta_error_code)}
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"state":"unknown"}
    return result


def link_batch(db, event, review, user):
    if review is None:
        if db.query(Pending.id).filter_by(tenant_id=event.tenant_id, event_id=event.id).first():
            raise HTTPException(409, "Review private replies first")
        return [event], []
    cfg = wa.configuration(user)
    if not cfg or not cfg.get("pilot") or cfg["binding"] != event.binding:
        raise HTTPException(403)
    events, sent = history(db, event, lock=True)
    if review.model_dump() != snapshot(events, sent) or any(m.state == "pending" for m in sent):
        raise HTTPException(409, "Review conversation again")
    return events, sent


def publish(db, batch, thread, person, user, remember, existing):
    events, sent = batch
    latest = source_event(events)
    if sent and thread.id is not None and wa.review_issue(db, thread, latest) == "ambiguous":
        raise HTTPException(409, "Conflicting contact")
    # Only share the exact transcript confirmed by the owner. Preserve the original receipt keys.
    keys = {}
    for row in sorted(events + sent, key=lambda r: (wa.utc(r.created), isinstance(r, Pending), r.id)):
        if isinstance(row, Event):
            if row.id == latest.id:
                wa_contacts.confirm(db, row, thread, person, user, remember, existing)
                keys[row.id] = db.query(Event.message_key).filter_by(id=row.id, tenant_id=user.tenant_id).scalar()
            else:
                keys[row.id] = wa_contacts.append_incoming(db, row, thread, user)
        else:
            if row.event_id not in keys:
                raise HTTPException(409, "Review message dates")
            previous = db.query(Message.id).filter_by(tenant_id=user.tenant_id, thread_id=thread.id).order_by(
                Message.id.desc()).first()
            db.add(Message(tenant_id=user.tenant_id, thread_id=thread.id, author_id=row.author_id,
                           request_key=row.outgoing_key, direction="outgoing", body=row.body, created=row.created))
            db.flush()
            db.add(Reply(tenant_id=user.tenant_id, binding=row.binding, incoming_key=keys[row.event_id],
                         outgoing_key=row.outgoing_key, provider_id=row.provider_id, state=row.state, meta_error_code=row.meta_error_code,
                         after_message_id=previous.id))
            if row.state in ("sent", "delivered", "read"):
                thread.state = "open"
            db.delete(row)
            db.flush()
    return {"id":thread.id}
