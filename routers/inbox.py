"""Team correspondence. No automatic delivery or provider receipts."""
import re
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import (CustomerModel as Customer, LeadModel as Lead, UserModel as User,
                    InboxPin, InboxThread as Thread, InboxMessage as Message, InboxTemplate as Template,
                    WhatsAppInboxEvent as Event, WhatsAppInboxReply as Reply, WhatsAppContactLink)
from services import wa_actions, inbox_team, wa_replies, wa_media, wa_errors
from services.audit import record_audit_event

router = APIRouter(prefix="/api/inbox", dependencies=[Depends(require_module("CORE")), Depends(verify_csrf)])
team = require_roles(*inbox_team.ROLES)
admin = require_roles("OWNER_ADMIN")
Channel = Literal["whatsapp", "email", "instagram", "messenger"]
State = Literal["pending", "open", "resolved"]
Kind = Literal["customer", "lead"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Content(Input):
    body: str = Field(min_length=1, max_length=3000)


class Entry(Content):
    kind: Kind
    contact_id: int = Field(gt=0)
    channel: Channel
    direction: Literal["incoming", "outgoing", "note"]
    request_key: UUID
    thread_id: int | None = Field(default=None, gt=0)


class Change(Input):
    state: State
    last_id: int = Field(gt=0)


class Pattern(Content):
    name: str = Field(min_length=1, max_length=80)
    channel: Literal["whatsapp", "email", "both"]

    @field_validator("body")
    @classmethod
    def known_fields(cls, value):
        rest = re.sub(r"{{(cliente|negocio|servicio|fecha|hora)}}", "", value)
        if "{" in rest or "}" in rest:
            raise ValueError("Unknown variable")
        return value


def find(db, user, model, key, lock=False):
    query = db.query(model).filter_by(id=key, tenant_id=user.tenant_id)
    item = (query.with_for_update() if lock else query).first()
    if not item:
        raise HTTPException(404, "Not found")
    return item


def save(db, user, action, item):
    try:
        db.flush()
        record_audit_event(db, action, item.__tablename__, "SUCCESS", actor=user,
                           resource_id=str(item.id), commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Conflict")


def contact(db, user, kind, key):
    if kind == "lead":
        lead = find(db, user, Lead, key)
        if not lead.converted_customer_id:
            return dict(kind=kind, id=key, name=lead.full_name, phone=lead.phone_primary,
                        email=lead.email, state=lead.stage)
        key = lead.converted_customer_id
    c = find(db, user, Customer, key)
    return dict(kind="customer", id=key, name=c.full_legal_name, phone=c.phone_primary,
                email=c.email, state=c.status)


def person(db, user, thread):
    return contact(db, user, "customer" if thread.customer_id else "lead",
                   thread.customer_id or thread.lead_id)


def stamp(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class Assignment(Input):
    assigned_user_id: int | None = Field(gt=0, le=2147483647, strict=True)
    revision: int = Field(ge=0, le=2147483646, strict=True)


class Read(Input):
    last_id: int = Field(gt=0, le=2147483647, strict=True)


@router.get("/team")
def roster(response: Response, user: User = Depends(team), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = inbox_team.members(db, user.tenant_id).with_entities(User.id, User.full_name).order_by(User.full_name, User.id)
    return dict(user_id=user.id, items=[dict(id=u.id, name=u.full_name) for u in rows])


@router.get("/summary")
def summary(response: Response, thread_id: int | None = Query(None, gt=0),
            user: User = Depends(team), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    unseen = inbox_team.unread(user).subquery()
    current = case((unseen.c.thread_id == thread_id, unseen.c.id))
    count, latest, focused = db.execute(select(
        func.count(unseen.c.id), func.max(unseen.c.id), func.max(current))).one()
    result = dict(user_id=user.id, tenant_id=user.tenant_id, unread=count, latest=latest)
    if thread_id:
        result["thread_latest"] = focused
    return result


@router.post("/threads/{key}/read")
def mark_read(key: int, data: Read, user: User = Depends(team), db: Session = Depends(get_db)):
    return inbox_team.mark_read(db, user, key, data.last_id)


class Personal(Read):
    action: Literal["pin", "unpin", "unread"]


@router.post("/threads/{key}/personal")
def personal(key: int, data: Personal, user: User = Depends(team), db: Session = Depends(get_db)):
    find(db, user, Thread, key, True)
    return inbox_team.personal(db, user, key, data.action, data.last_id)


class Search(Input):
    term: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00]+$")
    before: int | None = Field(default=None, gt=0, le=2147483647, strict=True)


@router.post("/threads/{key}/search")
def search_messages(key: int, data: Search, response: Response, user: User = Depends(team),
                    db: Session = Depends(get_db)):
    find(db, user, Thread, key)
    response.headers["Cache-Control"] = "private, no-store"
    q = db.query(Message).filter_by(tenant_id=user.tenant_id, thread_id=key)
    if data.before:
        q = q.filter(Message.id < data.before)
    rows = q.filter(Message.body.icontains(data.term, autoescape=True)).order_by(Message.id.desc()).limit(21).all()
    return dict(more=len(rows)>20, items=[dict(id=m.id, created=stamp(m.created),
                direction=m.direction, body=m.body) for m in rows[:20]])


@router.patch("/threads/{key}/assignment")
def assign(key: int, data: Assignment, user: User = Depends(team), db: Session = Depends(get_db)):
    find(db, user, Thread, key, True)
    return inbox_team.assign(db, user, key, data.assigned_user_id, data.revision)


@router.get("/threads")
def threads(search: str = Query("", max_length=120), state: State | None = None,
            channel: Channel | None = None, page: int = Query(1, ge=1, le=100000),
            assignee: str | None = Query(None, pattern=r"^(mine|unassigned|[1-9][0-9]{0,9})$"),
            unread_only: bool = False,
            user: User = Depends(team), db: Session = Depends(get_db)):
    t = user.tenant_id
    latest = select(func.max(Message.id)).where(
        Message.tenant_id == t, Message.thread_id == Thread.id).correlate(Thread).scalar_subquery()
    name = func.coalesce(Customer.full_legal_name, Lead.full_name)
    q = db.query(Thread, name, Message.body, Message.created, Reply.state).select_from(Thread).outerjoin(
        Lead, and_(Lead.id == Thread.lead_id, Lead.tenant_id == t)).outerjoin(
        Customer, and_(Customer.id == func.coalesce(Thread.customer_id, Lead.converted_customer_id),
                       Customer.tenant_id == t)).join(
        Message, and_(Message.id == latest, Message.tenant_id == t)).outerjoin(
        Reply, and_(Reply.tenant_id == t, Reply.outgoing_key == Message.request_key)).filter(Thread.tenant_id == t)
    q = inbox_team.with_team(q, user, assignee, unread_only)
    if state:
        q = q.filter(Thread.state == state)
    if channel:
        q = q.filter(Thread.channel == channel)
    if term := search.strip():
        q = q.filter(name.icontains(term, autoescape=True))
    rows = q.order_by(InboxPin.thread_id.isnot(None).desc(), Thread.updated.desc(), Thread.id.desc()).offset((page-1)*30).limit(31).all()
    metrics = inbox_team.timings(db, t, [row[0].id for row in rows[:30]])
    return dict(more=len(rows)>30, items=[
        dict(id=r.id, channel=r.channel, name=n, state=r.state, updated=stamp(r.updated), preview=b[:140],
             delivery=wa_replies.display_state(delivery, created),
             **inbox_team.metadata(*info), **metrics.get(r.id, {}))
        for r,n,b,created,delivery,*info in rows[:30]])


@router.get("/contacts/{kind}/{key}")
def history(kind: Kind, key: int, user: User = Depends(team), db: Session = Depends(get_db)):
    p = contact(db, user, kind, key)
    match = Thread.lead_id == key
    if p["kind"] == "customer":
        linked = select(Lead.id).where(Lead.tenant_id == user.tenant_id, Lead.converted_customer_id == p["id"])
        match = (Thread.customer_id == p["id"]) | Thread.lead_id.in_(linked)
    rows = db.query(Thread).filter(Thread.tenant_id == user.tenant_id, match).order_by(Thread.updated.desc())
    return dict(person=p, threads=[dict(id=r.id, channel=r.channel, state=r.state,
                                      updated=stamp(r.updated)) for r in rows])


@router.get("/threads/{key}")
def detail(key: int, response: Response, before: int | None = Query(None, gt=0),
           user: User = Depends(team), db: Session = Depends(get_db)):
    query = db.query(Thread).filter_by(tenant_id=user.tenant_id, id=key)
    row = inbox_team.with_team(query, user, thread_id=key).first()
    if row is None:
        raise HTTPException(404, "Not found")
    r, *info = row
    response.headers["Cache-Control"] = "no-store"
    q = db.query(Message, User.full_name, Event.id, Event.auto_linked, Reply.state, Reply.template_name,
                 Reply.meta_error_code, Reply.binding).select_from(Message).outerjoin(
        Reply, and_(Reply.tenant_id == user.tenant_id, Reply.outgoing_key == Message.request_key)
    ).outerjoin(
        Event, and_(Event.tenant_id == user.tenant_id, Event.message_key == Message.request_key)
    ).join(
        User, and_(User.tenant_id == user.tenant_id, User.id == Message.author_id)
    ).filter(Message.tenant_id == user.tenant_id, Message.thread_id == key)
    if before:
        q = q.filter(Message.id < before)
    rows = q.order_by(Message.id.desc()).limit(51).all()
    cfg = wa_replies.configuration(user) if r.channel == "whatsapp" else None
    attachments = wa_media.lookup(db, user, [
        "in:"+str(eid) if eid else m.request_key for m,_,eid,*_rest in rows
    ]) if r.channel == "whatsapp" else {}
    wa = wa_replies.options(db, user, r) if before is None else None
    actions = wa_actions.metadata(db, user, r, rows[:50], cfg, wa)
    remembered = None
    if before is None and user.role == "OWNER_ADMIN" and r.channel == "whatsapp":
        remembered = db.query(WhatsAppContactLink.source_key).filter_by(
            tenant_id=user.tenant_id, thread_id=r.id).scalar()
    return dict(id=r.id, remembered=remembered, person=person(db,user,r), channel=r.channel, state=r.state, more=len(rows)>50,
                **inbox_team.metadata(*info), **inbox_team.timings(db, user.tenant_id, [key]).get(key, {}),
                whatsapp=wa, pause_external=before is None and wa_replies.pause_external(db, r, wa),
                messages=[dict(**actions.get(m.id, {}), **attachments.get("in:"+str(event_id) if event_id else m.request_key, {}),
                               **wa_errors.diagnostic(delivery, code if cfg and cfg.get("pilot")
                                                      and cfg["binding"] == binding else None),
                               id=m.id, body=m.body, direction=m.direction, author=a, created=stamp(m.created),
                               auto_linked=bool(automatic), source="whatsapp_cloud" if event_id or delivery else "manual",
                               template=template, delivery=wa_replies.display_state(delivery, m.created))
                          for m,a,event_id,automatic,delivery,template,code,binding in reversed(rows[:50])])


@router.post("/messages")
def append(data: Entry, user: User = Depends(team), db: Session = Depends(get_db)):
    p = contact(db, user, data.kind, data.contact_id)
    tenant = user.tenant_id
    if data.thread_id:
        r = find(db, user, Thread, data.thread_id, True)
        if r.channel != data.channel or person(db,user,r) != p:
            raise HTTPException(409, "Refresh contact")
    else:
        field = Thread.customer_id if p["kind"] == "customer" else Thread.lead_id
        r = db.query(Thread).filter(Thread.tenant_id == tenant, Thread.channel == data.channel,
                                    field == p["id"]).with_for_update().first()
    old = db.query(Message).filter_by(tenant_id=tenant, request_key=str(data.request_key)).first()
    if old:
        if (r and old.thread_id == r.id and old.author_id == user.id and
                old.direction == data.direction and old.body == data.body):
            return dict(id=r.id)
        raise HTTPException(409, "Different request")
    now = datetime.now(timezone.utc)
    if not r:
        r = Thread(tenant_id=tenant, channel=data.channel, state="open", **{p["kind"]+"_id":p["id"]})
        db.add(r)
    if data.direction != "note":
        r.state = "pending" if data.direction == "incoming" else "open"
    r.updated = now
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Reload conversation")
    key = r.id
    m = Message(tenant_id=tenant, thread_id=key, author_id=user.id, body=data.body,
                created=now, request_key=str(data.request_key), direction=data.direction)
    db.add(m)
    save(db,user,"INBOX_LOG",m)
    return dict(id=key)


@router.patch("/threads/{key}")
def change(key: int, data: Change, user: User = Depends(team), db: Session = Depends(get_db)):
    r = find(db, user, Thread, key, True)
    if db.query(func.max(Message.id)).filter_by(tenant_id=user.tenant_id, thread_id=key).scalar() != data.last_id:
        raise HTTPException(409, "New messages")
    r.state = data.state
    save(db,user,"INBOX_STATE",r)
    return dict(id=key)


@router.get("/templates")
def templates(user: User = Depends(team), db: Session = Depends(get_db)):
    rows = db.query(Template).filter_by(tenant_id=user.tenant_id).order_by(Template.name)
    return dict(business=user.tenant.name, items=[
        dict(id=r.id, name=r.name, channel=r.channel, body=r.body) for r in rows])


@router.post("/templates")
def create(data: Pattern, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = Template(tenant_id=user.tenant_id, **data.model_dump())
    db.add(item)
    save(db,user,"INBOX_TEMPLATE_CREATE",item)
    return dict(id=item.id)


@router.put("/templates/{key}")
def update(key: int, data: Pattern, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = find(db,user,Template,key,True)
    item.name, item.body, item.channel = data.name, data.body, data.channel
    save(db,user,"INBOX_TEMPLATE_UPDATE",item)
    return dict(id=key)


@router.delete("/templates/{key}")
def remove(key: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = find(db,user,Template,key,True)
    db.delete(item)
    save(db,user,"INBOX_TEMPLATE_DELETE",item)
    return dict(id=key)
