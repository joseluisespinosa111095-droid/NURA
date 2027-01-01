"""Shared ownership is independent of message visibility and provider permissions."""
from datetime import timezone

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from models import (WhatsAppChatAction as Action, InboxPin, InboxAssignment as Assignment, InboxMessage as Message, InboxRead as Read,
                    InboxThread as Thread, UserModel as User, WhatsAppInboxReply as Reply)
from services.audit import record_audit_event

ROLES = ("OWNER_ADMIN", "CREDIT_ADVISOR", "SALES_AGENT", "OPERATIONS_OFFICER")


def eligible(tenant):
    return and_(User.tenant_id == tenant, User.is_active.is_(True),
                User.is_superadmin.is_(False), User.role.in_(ROLES))


def members(db, tenant):
    return db.query(User).filter(eligible(tenant))


def unread(user):
    return select(Message.id, Message.thread_id).outerjoin(Read, and_(
        Read.tenant_id == user.tenant_id, Read.user_id == user.id, Read.thread_id == Message.thread_id
    )).where(Message.tenant_id == user.tenant_id, Message.direction == "incoming",
             Message.id > func.coalesce(Read.through_id, 0))


def with_team(query, user, assignee=None, unread_only=False, thread_id=None):
    # Count only linked / logged incoming messages. The private review queue is separate.
    unseen = unread(user)
    if thread_id is not None:
        unseen = unseen.where(Message.thread_id == thread_id)
    counts = unseen.with_only_columns(
        Message.thread_id, func.count(Message.id).label("unread")
    ).group_by(Message.thread_id).subquery()
    q = query.outerjoin(Assignment, and_(
        Assignment.tenant_id == user.tenant_id, Assignment.thread_id == Thread.id
    )).outerjoin(User, and_(
        eligible(user.tenant_id), User.id == Assignment.assigned_user_id
    )).outerjoin(counts, counts.c.thread_id == Thread.id).add_columns(
        User.id, User.full_name, Assignment.revision, counts.c.unread, InboxPin.thread_id).outerjoin(
        InboxPin, and_(InboxPin.tenant_id == user.tenant_id, InboxPin.user_id == user.id,
                       InboxPin.thread_id == Thread.id))
    if assignee == "unassigned":
        q = q.filter(User.id.is_(None))
    elif assignee:
        q = q.filter(User.id == (user.id if assignee == "mine" else int(assignee)))
    if unread_only:
        q = q.filter(counts.c.unread > 0)
    return q


def metadata(assigned, name, revision, unread_count, pinned):
    return dict(assigned_user_id=assigned, assigned_name=name, revision=revision or 0,
                unread=unread_count or 0, pinned=bool(pinned))


def personal(db, user, thread_id, action, last_id):
    keys = dict(tenant_id=user.tenant_id, user_id=user.id, thread_id=thread_id)
    if action == "pin":
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        db.execute(insert(InboxPin).values(**keys).on_conflict_do_nothing())
    elif action == "unpin":
        db.query(InboxPin).filter_by(**keys).delete()
    else:
        messages = db.query(Message.id).filter_by(tenant_id=user.tenant_id, thread_id=thread_id)
        newest = messages.order_by(Message.id.desc()).first()
        incoming = messages.filter_by(direction="incoming").order_by(Message.id.desc()).first()
        if not incoming or not newest or newest.id != last_id:
            raise HTTPException(409, "Review the latest message")
        # Move only this reader's cursor, preserving any earlier unread messages.
        cursor = db.query(Read).filter_by(**keys).with_for_update().first()
        if cursor and cursor.through_id >= incoming.id:
            if incoming.id == 1:
                db.delete(cursor)
            else:
                cursor.through_id = incoming.id - 1
    db.commit()
    return dict(id=thread_id)


def mark_read(db, user, thread_id, last_id):
    # A later arrival must stay unread, even when the browser submits an older snapshot.
    if not db.query(Message.id).filter_by(tenant_id=user.tenant_id, thread_id=thread_id, id=last_id).first():
        raise HTTPException(404, "Not found")
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(Read).values(tenant_id=user.tenant_id, user_id=user.id, thread_id=thread_id,
                                    through_id=last_id)
    db.execute(statement.on_conflict_do_update(
        index_elements=[Read.tenant_id, Read.thread_id, Read.user_id],
        set_={"through_id": last_id}, where=Read.through_id < last_id))
    db.commit()
    return dict(id=thread_id)


def assign(db, user, thread_id, target, revision):
    # Caller locks the parent thread, which exists even for the first claim.
    tenant = user.tenant_id
    row = db.get(Assignment, (tenant, thread_id))
    if revision != (row.revision if row else 0):
        raise HTTPException(409, "Assignment changed")
    old = row.assigned_user_id if row else None
    current = old and members(db, tenant).filter(User.id == old).first()
    if user.role != "OWNER_ADMIN":
        if (current and old != user.id) or (not current and target != user.id):
            raise HTTPException(403, "Cannot change assignment")
    if target is not None and not members(db, tenant).filter(User.id == target).with_for_update().first():
        raise HTTPException(404, "Not found")
    if old == target:
        return dict(id=thread_id, revision=revision)
    if not row:
        row = Assignment(tenant_id=tenant, thread_id=thread_id)
        db.add(row)
    row.assigned_user_id = target
    row.revision = revision + 1
    try:
        record_audit_event(db, "INBOX_ASSIGN", "inbox_threads", "SUCCESS", actor=user,
                           resource_id=str(thread_id), commit=False,
                           details=dict(previous_assigned_user_id=old, assigned_user_id=target,
                                        version=row.revision))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Assignment changed")
    return dict(id=thread_id, revision=revision + 1)


def timings(db, tenant, ids):
    """Group consecutive incoming messages by the first successful reply that follows them."""
    if not ids:
        return {}
    answered = and_(Message.direction == "outgoing", Reply.appointment_id.is_(None), Action.reaction.isnot(True),
                    or_(Reply.id.is_(None), Reply.state.in_(("sent", "delivered", "read"))))
    next_reply = func.min(case((answered, Message.id))).over(
        partition_by=Message.thread_id, order_by=Message.id, rows=(0, None))
    events = select(Message.thread_id, Message.direction, Message.id, Message.created,
                    next_reply.label("reply_id")).outerjoin(
        Reply, and_(Reply.tenant_id == tenant, Reply.outgoing_key == Message.request_key)
    ).outerjoin(
        Action, and_(Action.tenant_id == tenant, Action.outgoing_key == Reply.outgoing_key)
    ).where(Message.tenant_id == tenant, Message.thread_id.in_(ids),
            Message.direction != "note").subquery().c
    # At most one unanswered round and the most recent completed round are needed.
    rank = func.row_number().over(partition_by=events.thread_id, order_by=func.max(events.id).desc())
    rounds = select(events.thread_id, events.reply_id, func.min(events.created).label("started"),
                    rank.label("position")).where(events.direction == "incoming").group_by(
        events.thread_id, events.reply_id).subquery()
    rows = db.execute(select(rounds.c.thread_id, rounds.c.started, Message.created).select_from(
        rounds).outerjoin(Message, and_(
            Message.tenant_id == tenant, Message.id == rounds.c.reply_id
        )).where(rounds.c.position <= 2).order_by(rounds.c.position))
    result = {}
    for key, started, sent in rows:
        metrics = result.setdefault(key, {})
        if sent is None:
            metrics["waiting_since"] = started if started.tzinfo else started.replace(tzinfo=timezone.utc)
        elif "response_seconds" not in metrics:
            metrics["response_seconds"] = max(0, int((sent - started).total_seconds()))
    return result
