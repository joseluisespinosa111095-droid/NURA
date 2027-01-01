"""Actions on linked pilot messages. Provider identifiers are resolved only on the server."""
from datetime import timedelta
from fastapi import HTTPException
from sqlalchemy import and_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import aliased

from models import (InboxMessage as Message, WhatsAppChatAction as Action, WhatsAppPeerReaction as Peer,
                    WhatsAppInboxEvent as Event, WhatsAppInboxReply as Reply, WhatsAppMedia as Media)
from services import wa_files, wa_media, wa_replies as wa
from services.wa_webhook import valid_id


def source(db, event, thread_id, message_id=None, key=None):
    # Never trust a phone, a provider ID or a copied quote supplied by the client.
    q = db.query(Event).join(Message, and_(Message.tenant_id == Event.tenant_id,
                                         Message.request_key == Event.message_key)).filter(
        Message.thread_id == thread_id, Message.direction == "incoming",
        Event.tenant_id == event.tenant_id, Event.binding == event.binding,
        Event.phone == event.phone, Event.sender_id == event.sender_id)
    row = q.filter(Message.id == message_id if message_id else Message.request_key == key).first()
    if not row or not valid_id(row.provider_id):
        raise HTTPException(409, "Message unavailable")
    return row


def content(target, text, reaction):
    if reaction:
        if not timedelta(0) <= wa.now() - wa.utc(target.created) < timedelta(days=30):
            raise HTTPException(409, "Reaction expired")
        return dict(type="reaction", reaction=dict(message_id=target.provider_id, emoji=text))
    payload = dict(type="text", text=dict(body=text, preview_url=False))
    if target:
        payload["context"] = dict(message_id=target.provider_id)
    return payload


def send(db, user, thread_id, data):
    cfg, thread, event = wa_media.checked(db, user, thread_id, data, lock=True)
    target = source(db, event, thread.id, message_id=data.message_id)
    reaction = data.emoji is not None
    body = data.emoji or data.body
    return wa.reserve_and_submit(db, user, thread, event, cfg, body, content(target, body, reaction),
        after_message_id=data.last_id, action=dict(target_key=target.message_key, reaction=reaction))


def retry_source(db, user, thread, event, data):
    # Only the current final, synchronously rejected request may be retried.
    # Never replay an accepted request, even if a failure receipt later arrived.
    result = db.query(Reply, Message).join(Message, and_(
        Message.tenant_id == Reply.tenant_id, Message.request_key == Reply.outgoing_key)).filter(
        Reply.tenant_id == user.tenant_id, Reply.binding == event.binding,
        Reply.incoming_key == event.message_key, Reply.state == "failed", Reply.provider_id.is_(None),
        Reply.after_message_id.isnot(None), Reply.appointment_id.is_(None),
        Message.thread_id == thread.id, Message.id == data.last_id, Message.author_id == user.id,
        Message.direction == "outgoing").first()
    if not result:
        raise HTTPException(409, "Retry unavailable")
    reply, msg = result
    action = db.get(Action, (user.tenant_id, msg.request_key))
    if action and action.retry_key:
        raise HTTPException(409, "Already retried")
    target = source(db, event, thread.id, key=action.target_key) if action else None
    media = db.query(Media).filter_by(tenant_id=user.tenant_id, binding=event.binding,
                                      origin=reply.outgoing_key).one_or_none()
    if media and (media.event_id != event.id or not media.content or action):
        raise HTTPException(409)
    file = wa_files.File(media.kind, media.filename, media.mime, media.content,
                         msg.body == "Nota de voz") if media else None
    return msg.request_key, msg.body, target, bool(action and action.reaction), file


def retry(db, user, thread_id, data):
    cfg, thread, event = wa_media.checked(db, user, thread_id, data, lock=True)
    key, body, target, reaction, file = retry_source(db, user, thread, event, data)
    if file:
        db.rollback()
        payload = wa_media.upload(cfg, file)
        db.expire_all()
        current, thread, event = wa_media.checked(db, user, thread_id, data, lock=True)
        if current != cfg or retry_source(db, user, thread, event, data) != (key, body, None, False, file):
            raise HTTPException(409)
    else:
        payload = content(target, body, reaction)
    return wa.reserve_and_submit(db, user, thread, event, cfg, body, payload, after_message_id=data.last_id,
        media=file, action=dict(target_key=target.message_key if target else None, reaction=reaction, retry_key=key))


def receive(db, tenant, binding, fields, obj):
    # A reaction updates only its own message. It never opens a new service window.
    if not isinstance(obj, dict) or not valid_id(obj.get("message_id")):
        return False
    emoji = obj.get("emoji", "")
    if not isinstance(emoji, str) or len(emoji) > 32 or (emoji and (
            not any(ord(ch) >= 0x2300 for ch in emoji) or
            any(not (0x2300 <= ord(ch) <= 0x2bff or 0x1f000 <= ord(ch) <= 0x1faff or
                     ch in "\u200d\ufe0f\u2640\u2642") for ch in emoji))):
        return False
    row = db.query(Reply.outgoing_key).join(Event, and_(
        Event.tenant_id == Reply.tenant_id, Event.message_key == Reply.incoming_key)).filter(
        Reply.tenant_id == tenant, Reply.binding == binding, Reply.provider_id == obj["message_id"],
        Reply.appointment_id.is_(None), Event.binding == binding, Event.phone == fields["phone"],
        Event.sender_id == fields["sender_id"]).first()
    if not row:
        return False
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    values = dict(emoji=emoji, observed=fields["created"])
    stmt = insert(Peer).values(tenant_id=tenant, outgoing_key=row.outgoing_key, **values)
    return bool(db.execute(stmt.on_conflict_do_update(index_elements=["tenant_id", "outgoing_key"],
        set_=values, where=Peer.observed < fields["created"])).rowcount)


def metadata(db, user, thread, rows, cfg, options):
    if not cfg or not cfg.get("pilot") or not rows:
        return {}
    keys = [m.request_key for m, *_ in rows]
    quoted = aliased(Message)
    result = {}
    details = db.query(Reply, Message, Action, quoted.body, Peer.emoji).join(Message, and_(
        Message.tenant_id == Reply.tenant_id, Message.request_key == Reply.outgoing_key)).outerjoin(
        Action, and_(Action.tenant_id == Reply.tenant_id, Action.outgoing_key == Reply.outgoing_key)).outerjoin(
        quoted, and_(quoted.tenant_id == Reply.tenant_id, quoted.thread_id == thread.id,
                     quoted.request_key == Action.target_key)).outerjoin(
        Peer, and_(Peer.tenant_id == Reply.tenant_id, Peer.outgoing_key == Reply.outgoing_key)).filter(
        Reply.tenant_id == user.tenant_id, Reply.binding == cfg["binding"],
        Message.thread_id == thread.id, Reply.outgoing_key.in_(keys))
    for reply, msg, action, quote, emoji in details:
        info = {}
        if action and quote:
            info.update(quote=quote[:160], reaction=action.reaction)
        if emoji:
            info["peer_reaction"] = emoji
        if action and action.retry_key:
            info["retried"] = True
        if (options and not options["reason"] and msg.id == rows[0][0].id and reply.state == "failed"
                and reply.provider_id is None and reply.after_message_id is not None and not reply.appointment_id
                and msg.author_id == user.id and not info.get("retried")):
            info["retryable"] = True
        result[msg.id] = info
    return result
