"""Opt-in, manually submitted replies to reviewed WhatsApp messages. No automatic sends."""
from datetime import datetime, timedelta, timezone
import json
import os
import re
from uuid import uuid4

import requests
from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from models import (CustomerModel, LeadModel, InboxThread as Thread, InboxMessage as Message,
                    WhatsAppInboxEvent as Event, WhatsAppInboxReply as Reply,
                    WhatsAppChatAction, WhatsAppInboxBlock as Block, WhatsAppPendingReply as Private)
from services import wa_errors
from services.audit import record_audit_event
from services.wa_webhook import bindings, inbox_routes, scope_key, valid_id

ORDER = {"pending": 0, "unknown": 1, "accepted": 2, "sent": 3, "failed": 4, "delivered": 5, "read": 6}
STOP = {"stop", "stopall", "unsubscribe", "end", "quit", "baja", "cancelar suscripción",
        "darme de baja", "no me escriban", "no me escribas", "no más mensajes", "no mas mensajes"}


def now():
    return datetime.now(timezone.utc)


def utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def configuration(user):
    """A receive binding alone grants no outbound rights. No default sender or token."""
    if os.getenv("WA_INBOX_SEND") != "true":
        return None
    pair, pilot = inbox_routes().get(user.tenant_id, (None, None))
    version = os.getenv("WA_INBOX_GRAPH_VERSION", "")
    if not pair or not re.fullmatch(r"v[0-9]{2}\.0", version):
        return None
    if pilot:
        token = os.getenv("WA_INBOX_REPLY_TOKEN", "").strip()
        if (user.role != "OWNER_ADMIN" or user.email != pilot.operator or not user.is_active
                or not pilot.recipients or len(token) < 24 or not token.isascii()
                or not token.isprintable() or " " in token
                or token in (os.getenv("WA_INBOX_APP_SECRET"), os.getenv("WA_INBOX_VERIFY_TOKEN"))):
            return None
        return dict(binding=scope_key(pair), phone_id=pair[1], token=token, version=version,
                    allowed=pilot.recipients, waba_id=pair[0], appointment_templates=set(), pilot=True)
    try:
        items = json.loads(os.environ["WA_INBOX_SENDERS"])
        if not isinstance(items, list):
            return None
        rows = [r for r in items if type(r["tenant_id"]) is int and r["tenant_id"] == user.tenant_id]
        if len(rows) != 1:
            return None
        row = rows[0]
        token, actors, allowed = row["token"], row["operators"], row["consenting_peers"]
        if ((row["waba_id"], row["phone_id"]) != pair or
                not isinstance(token, str) or not token.strip() or
                not isinstance(actors, list) or not all(type(n) is int and n > 0 for n in actors) or
                user.id not in actors or not isinstance(allowed, list) or
                not all(valid_id(v) and v != "*" for v in allowed)):
            return None
        templates = row.get("appointment_templates")
        if (os.getenv("WA_INBOX_REMINDERS") != "true" or user.role != "OWNER_ADMIN"
                or not isinstance(templates, list) or not 0 < len(templates) <= 20
                or not all(isinstance(k, str) and re.fullmatch(r"[0-9]{1,32}", k) for k in templates)):
            templates = []
        return dict(binding=scope_key(pair), phone_id=pair[1], token=token.strip(), version=version,
                    allowed=set(allowed), waba_id=pair[0], appointment_templates=set(templates))
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


def addresses(sender_id, phone):
    return [prefix + v for prefix, v in (("id:", sender_id), ("tel:", phone)) if v]


def suppress(db, tenant, binding, sender_id, phone):
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    for address in addresses(sender_id, phone):
        db.execute(insert(Block).values(tenant_id=tenant, binding=binding,
                                       address=address, created=now()).on_conflict_do_nothing())


def receive_stop(db, tenant, binding, fields):
    if fields["body"].casefold().strip(" \t\r\n.!¡¿?") in STOP:
        suppress(db, tenant, binding, fields["sender_id"], fields["phone"])


def identity(event):
    matches = []
    if event.sender_id:
        matches.append(Event.sender_id == event.sender_id)
    if event.phone:
        matches.append(Event.phone == event.phone)
    return or_(*matches)


def observed_pairs(event):
    # Only use pairs observed together on this business number to withhold sending.
    # Never infer a destination, consent or a CRM match from these pairs.
    return and_(Event.tenant_id == event.tenant_id, Event.binding == event.binding,
                Event.sender_id.isnot(None), Event.phone.isnot(None), identity(event))


def blocked(db, event):
    paired = observed_pairs(event)
    return db.query(Block).filter_by(tenant_id=event.tenant_id, binding=event.binding).filter(or_(
        Block.address.in_(addresses(event.sender_id, event.phone)),
        Block.address.in_(select("id:" + Event.sender_id).where(paired)),
        Block.address.in_(select("tel:" + Event.phone).where(paired)),
    )).first() is not None


def review_issue(db, thread, event):
    match = and_(Message.tenant_id == thread.tenant_id, Message.request_key == Event.message_key)
    paired = observed_pairs(event)
    sources = db.query(Event.id).outerjoin(Message, match).filter(
        Event.tenant_id == thread.tenant_id, Event.binding == event.binding, or_(
            identity(event),
            Event.phone.in_(select(Event.phone).where(paired).correlate(None)),
            Event.sender_id.in_(select(Event.sender_id).where(paired).correlate(None))))
    if sources.filter(Message.thread_id != thread.id).first():
        return "ambiguous"
    if sources.filter(Event.message_key.is_(None)).first():
        return "changed"
    return None


def active_contact(db, thread):
    if thread.customer_id:
        return db.query(CustomerModel.id).filter_by(
            tenant_id=thread.tenant_id, id=thread.customer_id, status="ACTIVE").first() is not None
    return db.query(LeadModel.id).filter_by(
        tenant_id=thread.tenant_id, id=thread.lead_id, converted_customer_id=None
    ).filter(LeadModel.stage.notin_(["LOST", "CONVERTED"])).first() is not None


def target(db, thread, cfg):
    """Use the actual reviewed sender. Never infer a destination from a CRM number."""
    if not cfg or thread.channel != "whatsapp":
        return None
    return db.query(Event, Message.id).join(
        Message, (Event.message_key == Message.request_key) & (Event.tenant_id == Message.tenant_id)
    ).filter(Event.tenant_id == thread.tenant_id, Event.binding == cfg["binding"],
             Message.thread_id == thread.id, Message.direction == "incoming"
             ).order_by(Event.created.desc(), Event.id.desc()).first()


def reason(db, thread, cfg, event, mid, *, chat=False):
    if blocked(db, event):
        return "blocked"
    destination = event.phone if cfg.get("pilot") else (event.sender_id or event.phone)
    if destination not in cfg["allowed"]:
        return "not_allowed"
    if cfg.get("pilot"):
        # A second identity in the same thread must not silently change the recipient.
        conflict = db.query(Event.id).join(Message, (Message.request_key == Event.message_key)
                                            & (Message.tenant_id == Event.tenant_id)).filter(
            Event.tenant_id == thread.tenant_id, Event.binding == event.binding,
            Message.thread_id == thread.id, or_(Event.phone.is_distinct_from(event.phone),
                                                Event.sender_id.is_distinct_from(event.sender_id)))
        if conflict.first():
            return "ambiguous"
    issue = review_issue(db, thread, event)
    if issue:
        return issue
    if thread.state == "resolved" or (thread.state != "pending" and not chat) or not active_contact(db, thread):
        return "closed"
    if not timedelta(0) <= now() - utc(event.created) < timedelta(hours=24):
        return "expired"
    last = db.query(Reply.state).filter_by(tenant_id=thread.tenant_id, incoming_key=event.message_key,
                                            appointment_id=None).order_by(Reply.id.desc()).first()
    if last:
        if not chat:
            return "attempted"
        # Never race an outstanding request, or silently repeat an uncertain send.
        if last.state in ("pending", "unknown"):
            return "unconfirmed"
    # The review queue shows newest first. Releasing older messages from the exact
    # same source later does not change the target or extend its service window.
    reviewed = select(Event.message_key).where(
        Event.tenant_id == thread.tenant_id, Event.binding == event.binding,
        Event.sender_id == event.sender_id, Event.phone == event.phone,
        Event.message_key.isnot(None), Event.created <= event.created)
    outbound = select(Reply.outgoing_key).where(Reply.tenant_id == thread.tenant_id)
    if chat:
        outbound = outbound.where(Reply.binding == cfg["binding"],
                                  or_(Reply.incoming_key.in_(reviewed), Reply.appointment_id.isnot(None)))
    else:
        outbound = outbound.where(Reply.appointment_id.isnot(None))
    if db.query(Message.id).filter_by(tenant_id=thread.tenant_id, thread_id=thread.id).filter(
            Message.id > mid, Message.direction != "note", ~Message.request_key.in_(outbound),
            ~Message.request_key.in_(reviewed)).first():
        return "changed"
    return None


def display_state(state, created):
    # A worker could terminate after reservation, including just after sending.
    if state == "pending" and now() - utc(created) > timedelta(minutes=2):
        return "unknown"
    return state


def options(db, user, thread):
    if thread.channel != "whatsapp":
        return None
    cfg = configuration(user)
    row = target(db, thread, cfg)
    if not row:
        return None
    event, mid = row
    chat = bool(cfg.get("pilot"))
    issue = reason(db, thread, cfg, event, mid, chat=chat)
    # Only the authorized pilot operator may open a matching private review.
    # Never expose the pending transcript in the team's thread or match by suffix.
    review = {}
    if chat and issue == "changed":
        pending = db.query(Event.id).filter_by(
            tenant_id=thread.tenant_id, binding=event.binding, phone=event.phone,
            sender_id=event.sender_id, message_key=None).order_by(Event.id.desc()).first()
        if pending:
            review["review_id"] = pending.id
    return dict(reply_to=mid, chat=chat, **review, until=utc(event.created) + timedelta(hours=24),
                reminders=bool(cfg["appointment_templates"]),
                hint=("ID …" + event.sender_id[-6:] if event.sender_id and not cfg.get("pilot")
                      else "•••• " + event.phone[-4:] if event.phone else "—"),
                reason=issue)


def pause_external(db, thread, options):
    """Do not offer a manual handoff around a known withdrawal or unresolved identity."""
    if thread.channel != "whatsapp":
        return False
    if options:
        return options["reason"] in ("blocked", "ambiguous", "changed", "not_allowed")
    pair = bindings().get(thread.tenant_id)
    row = target(db, thread, {"binding": scope_key(pair)}) if pair else None
    if not row:
        return False
    return blocked(db, row[0]) or bool(review_issue(db, thread, row[0]))


def checked(db, user, thread_id, data):
    if not data.confirm:
        raise HTTPException(403)
    return snapshot(db, user, thread_id, data.reply_to, data.last_id, lock=True)


def snapshot(db, user, thread_id, reply_to, last_id, *, lock=False):
    cfg = configuration(user)
    if not cfg:
        raise HTTPException(403)
    if not 0 < thread_id <= 2147483647:
        raise HTTPException(404)
    query = db.query(Thread).filter_by(tenant_id=user.tenant_id, id=thread_id, channel="whatsapp")
    thread = (query.with_for_update() if lock else query).first()
    if not thread:
        raise HTTPException(404)
    row = target(db, thread, cfg)
    last = db.query(Message.id).filter_by(tenant_id=user.tenant_id, thread_id=thread_id
                                         ).order_by(Message.id.desc()).first()
    if not row or row[1] != reply_to or not last or last.id != last_id:
        raise HTTPException(409, "Review the latest message")
    return cfg, thread, row[0]


def stop(db, user, thread_id, data):
    _, _, event = checked(db, user, thread_id, data)
    suppress(db, user.tenant_id, event.binding, event.sender_id, event.phone)
    record_audit_event(db, "WA_INBOX_STOP", "wa_inbox_events", "SUCCESS", actor=user,
                       resource_id=str(event.id), commit=False)
    db.commit()
    return {"id": thread_id, "blocked": True}


def submit(cfg, payload):
    try:
        res = requests.post(
            f"https://graph.facebook.com/{cfg['version']}/{cfg['phone_id']}/messages",
            headers={"Authorization": "Bearer " + cfg["token"]}, json=payload,
            timeout=(3, 8), allow_redirects=False)
        if 400 <= res.status_code < 500 and res.status_code != 408:
            return "failed", None, wa_errors.rejected(res, "send")
        if 200 <= res.status_code < 300:
            mid = res.json()["messages"][0]["id"]
            if valid_id(mid):
                return "accepted", mid, None
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        pass
    return "unknown", None, None


def send(db, user, thread_id, data):
    cfg, thread, event = checked(db, user, thread_id, data)
    if data.chat and not cfg.get("pilot"):
        raise HTTPException(403)
    if reason(db, thread, cfg, event, data.reply_to, chat=data.chat):
        raise HTTPException(409, "Reply unavailable")
    payload = dict(type="text", text={"body": data.body, "preview_url": False})
    if not data.chat:
        payload["context"] = {"message_id": event.provider_id}
    return reserve_and_submit(db, user, thread, event, cfg, data.body, payload,
                              after_message_id=data.last_id if data.chat else None)


def reserve_and_submit(db, user, thread, event, cfg, body, content, *, after_message_id=None, media=None, action=None, **reminder):
    tenant, thread_id, key = user.tenant_id, thread.id, str(uuid4())
    if cfg.get("pilot"):
        if reminder or event.phone not in cfg["allowed"] or event.binding != cfg["binding"]:
            raise HTTPException(403)
        destination = {"to": event.phone}
    else:
        destination = {"recipient": event.sender_id} if event.sender_id else {"to": event.phone}
    payload = dict(messaging_product="whatsapp", recipient_type="individual",
                   biz_opaque_callback_data=key, **destination, **content)
    if media:
        from services.wa_media import reserve
        reserve(db, event, key, media)
    thread.updated = now()
    db.add(Message(tenant_id=tenant, thread_id=thread_id, author_id=user.id, direction="outgoing",
                   request_key=key, created=thread.updated, body=body))
    try:
        db.flush()
        item = Reply(tenant_id=tenant, binding=event.binding, incoming_key=event.message_key,
                     outgoing_key=key, after_message_id=after_message_id, state="pending", **reminder)
        db.add(item)
        db.flush()
        if action:
            db.add(WhatsAppChatAction(tenant_id=tenant, outgoing_key=key, **action))
            db.flush()
        audit_action = "WA_INBOX_REMINDER" if reminder else "WA_INBOX_REPLY"
        record_audit_event(db, audit_action, "wa_inbox_replies", "SUCCESS", actor=user,
                           resource_id=str(item.id), details={"stage": "reserved"}, commit=False)
        # Durable single attempt. No open transaction during provider I/O.
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Reply already reserved")
    state, provider_id, code = submit(cfg, payload)
    item = db.query(Reply).filter_by(tenant_id=tenant, outgoing_key=key).populate_existing().with_for_update().one()
    # A signed receipt can arrive before the HTTP response.
    if item.state == "pending":
        # The attempt is durable. A conflicting provider ID cannot establish a second
        # acceptance and must never trigger a second submission.
        try:
            with db.begin_nested():
                item.state, item.provider_id, item.meta_error_code = state, provider_id, code
                db.flush()
        except IntegrityError:
            if not provider_id or not db.query(Reply.id).filter_by(
                    binding=item.binding, provider_id=provider_id).first():
                raise
            item.state, item.provider_id = "unknown", None
    result = {"id": thread_id, "state": item.state, **wa_errors.diagnostic(item.state, item.meta_error_code)}
    db.commit()
    return result


def receipt(db, tenant, binding, status, *, pilot=None):
    mid, state = status.get("id"), status.get("status")
    if not valid_id(mid) or state not in ("sent", "delivered", "read", "failed"):
        return
    trace = status.get("biz_opaque_callback_data")
    q = db.query(Reply).filter_by(tenant_id=tenant, binding=binding)
    if trace is not None:
        if not valid_id(trace) or len(trace) != 36:
            return
        q = q.filter_by(outgoing_key=trace)
    else:
        q = q.filter_by(provider_id=mid)
    item = q.with_for_update().first()
    private = False
    if item is None and pilot:
        pending = db.query(Private).filter_by(tenant_id=tenant, binding=binding)
        pending = pending.filter_by(outgoing_key=trace) if trace else pending.filter_by(provider_id=mid)
        item = pending.with_for_update().first()
        private = item is not None
    if (not item or item.provider_id not in (None, mid) or ORDER[state] <= ORDER[item.state]
            or status.get("recipient_type") == "group"):
        return
    query = db.query(Event).filter_by(tenant_id=tenant, binding=binding)
    source = (query.filter_by(id=item.event_id, message_key=None) if private else
              query.filter_by(message_key=item.incoming_key)).one_or_none()
    if source is None:
        return
    if pilot:
        if (source.phone not in pilot.recipients or status.get("recipient_id") != source.phone
                or (status.get("recipient_user_id") is not None
                    and status["recipient_user_id"] != source.sender_id) or (not private and item.appointment_id is not None)):
            return
    elif source.sender_id:
        if status.get("recipient_user_id") != source.sender_id:
            return
    elif status.get("recipient_id") != source.phone:
        return
    if not item.provider_id and db.query(Reply.id).filter_by(binding=binding, provider_id=mid).first():
        return
    if not item.provider_id and db.query(Private.id).filter_by(binding=binding, provider_id=mid).first():
        return
    item.meta_error_code = wa_errors.receipt_code(status) if state == "failed" else None
    item.provider_id, item.state = mid, state
    db.flush()
    if private or item.appointment_id is not None or db.query(WhatsAppChatAction).filter_by(
            tenant_id=tenant, outgoing_key=item.outgoing_key, reaction=True).first():
        return True  # A proactive reminder never answers a pending question.
    # A late receipt must not resolve a subsequent inbound or undo a manual resolution.
    sent = db.query(Message).filter_by(tenant_id=tenant, request_key=item.outgoing_key).one()
    thread = db.query(Thread).filter_by(tenant_id=tenant, id=sent.thread_id).with_for_update().first()
    if thread.state != "resolved" and not db.query(Message.id).filter_by(
            tenant_id=tenant, thread_id=sent.thread_id).filter(
                Message.id > sent.id, Message.direction != "note",
                ~Message.request_key.in_(db.query(Reply.outgoing_key).filter(
                    Reply.tenant_id == tenant, Reply.appointment_id.isnot(None)))).first():
        thread.state = "pending" if state == "failed" else "open"
        db.flush()
    return True
