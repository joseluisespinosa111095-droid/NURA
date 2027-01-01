"""Scheduled work and today's results. Dates live in the existing CRM records."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, String, cast, func, literal, select, union_all

from core.config import CLOSED_LEAD_STAGES, OPEN_COMMERCE_QUOTE_STATUSES
from core.utils import get_local_day_bounds_utc
from models import (AuditLogModel as Audit, CommerceQuoteModel as Quote, CustomerModel as Customer,
                    InteractionModel as Event, LeadModel as Lead, FollowUpLogModel as Log)
from services.audit import record_audit_event
from services.audit_details import read_audit_details
from services.daily_queue import (
    DailyQueueError, DailyQueueNotFoundError, DailyQueueValidationError, _as_utc,
    _parse_iso_datetime_utc, record_follow_up_result, sync_lead_call,
)

PAGE = 50
RESULT = "DAILY_QUEUE_RESULT_LOGGED"
MOVED = "DAILY_FOLLOW_UP_MOVED"
CALENDAR = "CALENDAR_ACTIVITY_DISPOSITION"


def upcoming(db, tenant, enabled, offset):
    """One page in date order. A linked appointment already represents its quote."""
    _, end, _, _ = get_local_day_bounds_utc()
    at = func.coalesce(Lead.next_action_at, Lead.next_follow_up_at)
    queries = [
        select(literal("lead").label("entity_type"), Lead.id.label("entity_id"),
               Lead.full_name.label("client_name"), Lead.lead_number.label("reference_code"),
               at.label("next_action_at"), Lead.next_follow_up_type.label("activity_type"),
               cast(None, Integer).label("interaction_id"), Lead.next_action_note.label("last_note")
               ).where(Lead.tenant_id == tenant, Lead.stage.notin_(list(CLOSED_LEAD_STAGES)), at > end),
        select(literal("customer"), Customer.id, Customer.full_legal_name, Customer.customer_number,
               Event.next_follow_up_at, func.coalesce(Event.next_follow_up_type, Event.interaction_type),
               Event.id, Event.content).select_from(Event).join(
            Customer, (Customer.id == Event.customer_id) & (Customer.tenant_id == tenant)
        ).where(Event.tenant_id == tenant, Event.lead_id.is_(None), Event.next_follow_up_at > end),
    ]
    if "COMMERCE" in enabled:
        linked = select(Event.id).where(
            Event.tenant_id == tenant, Event.calendar_ref == literal("quote/") + cast(Quote.id, String),
            Event.next_follow_up_at == Quote.next_action_at).exists()
        latest = select(Log.message_summary).where(
            Log.tenant_id == tenant, Log.entity_type == "deal", Log.entity_id == Quote.id,
            Log.channel.notin_(["whatsapp_prepared", "whatsapp_open_requested"])
        ).order_by(Log.created_at.desc(), Log.id.desc()).limit(1).scalar_subquery()
        queries.append(select(
            literal("deal"), Quote.id, func.coalesce(Customer.full_legal_name, Lead.full_name),
            Quote.quote_number, Quote.next_action_at, literal("QUOTE"), cast(None, Integer), func.coalesce(latest, Quote.notes)
        ).select_from(Quote).outerjoin(
            Customer, (Customer.id == Quote.customer_id) & (Customer.tenant_id == tenant)
        ).outerjoin(Lead, (Lead.id == Quote.lead_id) & (Lead.tenant_id == tenant)).where(
            Quote.tenant_id == tenant, Quote.status.in_(list(OPEN_COMMERCE_QUOTE_STATUSES)),
            Quote.next_action_at > end, ~linked))
    rows = union_all(*queries).subquery()
    results = db.execute(select(rows).order_by(
        rows.c.next_action_at, rows.c.entity_type, rows.c.entity_id, rows.c.interaction_id
    ).offset(offset).limit(PAGE + 1)).mappings().all()
    return dict(items=[dict(row, next_action_at=_as_utc(row["next_action_at"]).isoformat())
                       for row in results[:PAGE]], more=len(results) > PAGE)


def completed(db, user, enabled):
    """Only my results in the business day. Never count drafts, nudges or date edits."""
    start, end, _, _ = get_local_day_bounds_utc()
    tenant = user.tenant_id
    models = {"lead": (Lead, Lead.full_name), "customer": (Customer, Customer.full_legal_name)}
    if "COMMERCE" in enabled:
        models["deal"] = (Quote, Quote.quote_number)
    kinds = set(models)
    if "LENDING" in enabled:
        kinds.add("loan")
    if "BROKER" in enabled:
        kinds.add("broker_case")
    entries = db.query(Audit).filter(
        Audit.tenant_id == tenant, Audit.actor_user_id == user.id, Audit.scope == "TENANT",
        Audit.created_at.between(start, end), Audit.outcome == "SUCCESS",
        Audit.event_type.in_([RESULT, CALENDAR])
    ).order_by(Audit.created_at.desc(), Audit.id.desc()).all()
    items = []
    for event in entries:
        meta = read_audit_details(event.details_json) or {}
        kind = event.resource_type.lower()
        key = event.resource_id
        outcome = meta.get("event", "result")
        if event.event_type == CALENDAR:
            outcome = meta.get("outcome", "").lower()
            if outcome not in ("attended", "no_show"):
                continue
            kind = meta.get("contact_type", kind).lower()
            key = meta.get("contact_id")
        if kind not in kinds or not key or not key.isdecimal():
            continue
        items.append(dict(entity_type=kind, entity_id=int(key), outcome=outcome,
                          activity_type=meta.get("activity_type"), stage=meta.get("stage"),
                          at=_as_utc(event.created_at).isoformat(), next_action_at=meta.get("rescheduled_at")))
    names = {}
    for kind, (model, field) in models.items():
        ids = {r["entity_id"] for r in items if r["entity_type"] == kind}
        if ids:
            names[kind] = dict(db.query(model.id, field).filter(
                model.tenant_id == tenant, model.id.in_(ids)).all())
    for row in items:
        row["client_name"] = names.get(row["entity_type"], {}).get(row["entity_id"])
    return dict(items=items, more=False)


def conflict():
    raise DailyQueueError("El pendiente cambió. Actualiza Tu Día antes de continuar.", status_code=409)


def lock_task(db, tenant, kind, key, interaction_id):
    if kind == "customer":
        if not interaction_id:
            raise DailyQueueValidationError("Selecciona una llamada pendiente.")
        obj = db.query(Event).filter_by(tenant_id=tenant, customer_id=key, id=interaction_id,
                                       lead_id=None).with_for_update().first()
        if not obj:
            raise DailyQueueNotFoundError("Llamada no encontrada.")
        if (obj.assigned_user_id or obj.calendar_ref or not obj.next_follow_up_at or
                (obj.next_follow_up_type or obj.interaction_type) == "MEETING"):
            conflict()
        return obj, _as_utc(obj.next_follow_up_at)
    model = Lead if kind == "lead" else Quote
    obj = db.query(model).filter_by(tenant_id=tenant, id=key).with_for_update().first()
    if not obj:
        raise DailyQueueNotFoundError("Seguimiento no encontrado.")
    if kind == "lead":
        if obj.stage in CLOSED_LEAD_STAGES or obj.next_follow_up_type == "MEETING":
            conflict()
        return obj, _as_utc(obj.next_action_at or obj.next_follow_up_at)
    if obj.status not in OPEN_COMMERCE_QUOTE_STATUSES or db.query(Event.id).filter_by(
            tenant_id=tenant, calendar_ref=f"quote/{key}", next_follow_up_at=obj.next_action_at).first():
        conflict()
    return obj, _as_utc(obj.next_action_at)


def plan_call(db, user, kind, key, data, ip):
    tenant = user.tenant_id
    obj, before = lock_task(db, tenant, kind, key, data.interaction_id)
    if before != _parse_iso_datetime_utc(data.expected_at):
        conflict()
    now = datetime.now(timezone.utc)
    if data.mode == "undo":
        # Resolve the old time server-side, restricted to this user's latest change.
        last = db.query(Audit).filter(
            Audit.tenant_id == tenant, Audit.resource_type == kind, Audit.resource_id == str(key),
            Audit.event_type.in_([MOVED, RESULT]), Audit.outcome == "SUCCESS"
        ).order_by(Audit.id.desc()).first()
        if (not last or last.actor_user_id != user.id or last.id != data.undo_id or
                _as_utc(last.created_at) < now - timedelta(minutes=5)):
            conflict()
        meta = read_audit_details(last.details_json) or {}
        if (meta.get("event") not in ("postpone", "contact") or
                meta.get("interaction_id") != (str(data.interaction_id) if data.interaction_id else None) or
                before != _parse_iso_datetime_utc(meta.get("rescheduled_at"))):
            conflict()
        target = _parse_iso_datetime_utc(meta.get("scheduled_at"))
        if not target:
            conflict()
    else:
        target = _parse_iso_datetime_utc(data.next_action_at)
        if not target or target <= now or target == before:
            raise DailyQueueValidationError("Elige una nueva fecha y hora futura.")
    interaction_id = data.interaction_id
    if data.mode == "contact":
        result = record_follow_up_result(
            db, tenant_id=tenant, user=user, entity_type=kind, entity_id=key,
            channel="call", note=(data.note or "").strip() or "Llamada · Volver a contactar",
            next_action_at=target.isoformat(), interaction_id=interaction_id, ip_address=ip)
        if kind == "customer":
            interaction_id = result["log_id"]
    elif kind == "customer":
        obj.next_follow_up_at = target
    elif kind == "lead":
        sync_lead_call(db, obj, target)
        obj.next_action_at = obj.next_follow_up_at = target
        obj.next_follow_up_type = "CALL"
    else:
        obj.next_action_at = target
    record_audit_event(
        db, RESULT if data.mode == "contact" else MOVED, kind, "SUCCESS",
        actor=user, resource_id=str(key), ip_address=ip, commit=False,
        details={"event": data.mode, "scheduled_at": before.isoformat() if before else None,
                 "rescheduled_at": target.isoformat(), "interaction_id": interaction_id})
    last_id = db.query(func.max(Audit.id)).filter_by(
        tenant_id=tenant, actor_user_id=user.id, resource_type=kind, resource_id=str(key),
        event_type=RESULT if data.mode == "contact" else MOVED).scalar()
    return dict(next_action_at=target.isoformat(), interaction_id=interaction_id,
                undo_id=last_id if before and data.mode != "undo" else None)
