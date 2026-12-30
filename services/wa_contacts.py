"""Only explicit, tenant- and line-scoped owner decisions can route later texts."""
import re
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import or_

from core.utils import normalize_phone_number
from models import (CustomerModel as Customer, LeadModel as Lead, InboxThread as Thread,
                    InboxMessage as Message, WhatsAppInboxEvent as Event,
                    WhatsAppContactLink as Link, UserModel)
from services import wa_replies
from services.audit import record_audit_event


def numbers(phone):
    if not phone or len(phone) < 10:
        return set()
    digits = normalize_phone_number(phone)
    # Allow a previously reviewed US contact stored locally without +1.
    # These aliases are for directory checks, never for selecting a route.
    if len(digits) == 11 and digits.startswith("1"):
        return {digits, digits[1:]}
    return {digits}


def contacts(db, event):
    vals = numbers(event.phone)
    c = db.query(Customer).filter(Customer.tenant_id == event.tenant_id, or_(
        Customer.phone_primary_normalized.in_(vals), Customer.phone_secondary_normalized.in_(vals)))
    l = db.query(Lead).filter(Lead.tenant_id == event.tenant_id,
                              Lead.converted_customer_id.is_(None), Lead.phone_primary_normalized.in_(vals))
    return c, l


def exclusive(db, event, person):
    if not person or person.phone_primary_normalized not in numbers(event.phone):
        return False
    # A national-format alias must never override an explicit country prefix.
    raw = re.sub(r"\D", "", person.phone_primary)
    if len(raw) > 10 and raw != event.phone:
        return False
    c, l = contacts(db, event)
    if isinstance(person, Customer):
        c = c.filter(Customer.id != person.id)
        if person.status != "ACTIVE":
            return False
    else:
        l = l.filter(Lead.id != person.id)
        if person.converted_customer_id or person.stage in ("LOST", "CONVERTED"):
            return False
    return not c.first() and not l.first() and not wa_replies.blocked(db, event)


def matches(db, event):
    keys = []
    if event.phone:
        keys.append(Link.phone == event.phone)
    if event.sender_id:
        keys.append(Link.sender_id == event.sender_id)
    return db.query(Link).filter_by(tenant_id=event.tenant_id, binding=event.binding).filter(
        or_(*keys)).order_by(Link.phone).with_for_update().all()


def remove(db, link, user=None):
    db.delete(link)
    record_audit_event(db, "WA_INBOX_FORGET" if user else "WA_INBOX_PAUSE", "inbox_threads",
                       "SUCCESS", actor=user, tenant_id=link.tenant_id, scope="TENANT",
                       resource_id=str(link.thread_id), commit=False)


def append_incoming(db, event, thread, actor, *, automatic=False):
    thread.state = "pending"
    thread.updated = wa_replies.now()
    db.flush()
    key = str(uuid4())
    db.add(Message(tenant_id=event.tenant_id, thread_id=thread.id, author_id=actor.id,
                   direction="incoming", created=event.created, request_key=key, body=event.body))
    db.flush()
    # Also guard engines where SELECT FOR UPDATE is a no-op.
    changed = db.query(Event).filter_by(tenant_id=event.tenant_id, binding=event.binding,
                                        id=event.id, message_key=None).update(
        {"message_key": key, "body": None, "auto_linked": automatic}, synchronize_session=False)
    if changed != 1:
        raise HTTPException(409, "Already linked")
    record_audit_event(db, "WA_INBOX_AUTO_LINK" if automatic else "WA_INBOX_LINK",
                       "wa_inbox_events", "SUCCESS", actor=None if automatic else actor,
                       scope="TENANT", tenant_id=event.tenant_id, resource_id=str(event.id), commit=False)
    return key


def confirm(db, event, thread, person, actor, remember, existing):
    if remember:
        if existing or not exclusive(db, event, person):
            raise HTTPException(409, "Review sender before remembering")
        thread.state = "pending"
        thread.updated = wa_replies.now()
        db.flush()
        # A previously confirmed conflicting identity is not safe to automate.
        if wa_replies.review_issue(db, thread, event) == "ambiguous":
            raise HTTPException(409, "Ambiguous sender")
    for prior in existing:
        # Reviewing an older pending item on the same thread is not a revocation.
        if (prior.thread_id != thread.id or prior.sender_id != event.sender_id
                or prior.phone != event.phone):
            remove(db, prior, actor)
    key = append_incoming(db, event, thread, actor)
    if remember:
        db.add(Link(tenant_id=event.tenant_id, binding=event.binding, phone=event.phone,
                    sender_id=event.sender_id, thread_id=thread.id, actor_id=actor.id,
                    source_key=key, confirmed_at=wa_replies.now()))
        record_audit_event(db, "WA_INBOX_REMEMBER", "inbox_threads", "SUCCESS", actor=actor,
                           resource_id=str(thread.id), commit=False)
    return {"id": thread.id}


def route_incoming(db, event):
    links = matches(db, event)
    if not links:
        return
    link = links[0]
    if len(links) != 1 or event.phone != link.phone or event.sender_id != link.sender_id:
        for item in links:
            remove(db, item)
        return
    if wa_replies.utc(event.created) < wa_replies.utc(link.confirmed_at).replace(microsecond=0):
        return  # Late arrivals predating the owner's choice stay private.
    tid = event.tenant_id
    actor = db.query(UserModel).filter_by(tenant_id=tid, id=link.actor_id, role="OWNER_ADMIN",
                                         is_active=True, is_superadmin=False).first()
    thread = db.query(Thread).filter_by(tenant_id=tid, id=link.thread_id, channel="whatsapp").with_for_update().first()
    if not actor or not thread:
        remove(db, link)
        return
    model = Customer if thread.customer_id else Lead
    person = db.query(model).filter_by(tenant_id=tid, id=thread.customer_id or thread.lead_id).with_for_update().first()
    if not exclusive(db, event, person):
        remove(db, link)
        return
    append_incoming(db, event, thread, actor, automatic=True)
