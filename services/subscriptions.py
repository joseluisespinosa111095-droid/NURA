"""Platform-only contract metadata, seat enforcement and aggregate usage."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from sqlalchemy import func

from core.config import PLATFORM_TENANT_SLUG
from core.utils import business_zone, get_crm_timezone
from models import (AuditLogModel as Audit, CommerceItemModel, CustomerDocumentModel, RateLimitModel,
                    RealEstateMedia, TenantModel, TenantSubscription, UserModel, WhatsAppMedia)
from services.activation import ACTIVITY, events, progress
from services.audit import record_audit_event
from services.commercial_advice import DAILY_LIMIT, advice_bucket
from services.modules import (get_enabled_module_codes, get_tenant_module_config,
                              intelligence_permission, whatsapp_permitted)
from services.wa_webhook import inbox_routes


class SubscriptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=0, le=2147483646)
    plan: Literal["essential", "intelligence", "pro"] | None
    status: Literal["unassigned", "trial", "active", "past_due", "cancelled"]
    seat_limit: int | None = Field(strict=True, ge=1, le=2147483647)
    trial_start: date | None
    trial_end: date | None
    intelligence: StrictBool | None
    whatsapp: StrictBool | None

    @model_validator(mode="after")
    def valid_dates(self):
        if (self.trial_start is None) != (self.trial_end is None):
            raise ValueError("Specify both trial dates")
        if self.status == "trial" and not self.trial_start:
            raise ValueError("Trial dates required")
        if self.trial_start and self.trial_start > self.trial_end:
            raise ValueError("Invalid trial date range")
        return self


def business(db, tid, *, lock=False):
    query = db.query(TenantModel).filter(TenantModel.id == tid, TenantModel.slug != PLATFORM_TENANT_SLUG)
    if lock:
        # SQLite ignores FOR UPDATE. Acquire its writer lock before checking the count.
        if db.get_bind().dialect.name == "sqlite":
            query.update({TenantModel.is_active: TenantModel.is_active}, synchronize_session=False)
        query = query.with_for_update()
    tenant = query.first()
    if not tenant:
        raise HTTPException(404, "Business not found")
    return tenant


def active_count(db, tid):
    return db.query(UserModel.id).filter_by(tenant_id=tid, is_active=True).count()


def require_seat(db, tid):
    # A subscription may not exist yet. Always serialize on the parent business.
    business(db, tid, lock=True)
    limit = db.query(TenantSubscription.seat_limit).filter_by(tenant_id=tid).scalar()
    if limit and active_count(db, tid) >= limit:
        raise HTTPException(409, "Se alcanzó el límite de usuarios activos del negocio.")


def settings(row):
    return dict(revision=row.revision if row else 0, status=row.status if row else "unassigned",
                **{key: getattr(row, key, None) for key in
                   ("plan", "seat_limit", "trial_start", "trial_end", "intelligence", "whatsapp")})


def update(db, tid, payload, actor, ip):
    tenant = business(db, tid, lock=True)
    row = db.get(TenantSubscription, tid)
    old = settings(row)
    if payload.revision != old["revision"]:
        raise HTTPException(409, "Las condiciones cambiaron. Actualiza antes de guardar.")
    if payload.seat_limit and payload.seat_limit < active_count(db, tid):
        raise HTTPException(409, "El límite es menor al número de usuarios activos.")
    values = payload.model_dump(exclude={"revision"})
    changed = [key for key, value in values.items() if value != old[key]]
    if not changed:
        return old
    if not row:
        row = TenantSubscription(tenant_id=tenant.id)
        db.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    row.revision = payload.revision + 1
    record_audit_event(db, "PLATFORM_SUBSCRIPTION_UPDATED", "tenant", "SUCCESS", actor=actor,
                       ip_address=ip, resource_id=tid, scope="PLATFORM", commit=False,
                       details={"fields": changed, "revision": row.revision, "status": row.status,
                                "code": row.plan or "unassigned", "count": row.seat_limit or 0,
                                "intelligence_mode": str(row.intelligence), "whatsapp_mode": str(row.whatsapp),
                                "trial_start": str(row.trial_start), "trial_end": str(row.trial_end)})
    result = settings(row)
    db.commit()
    return result


def file_usage(db, tid):
    # SQL returns byte counts, never private attachments, names or message bodies.
    def size(model, *fields):
        values = db.query(*(func.sum(field) for field in fields)).filter(model.tenant_id == tid).one()
        return sum(int(v or 0) for v in values)
    return dict(documents=size(CustomerDocumentModel, CustomerDocumentModel.file_size_bytes),
                catalog=size(CommerceItemModel, func.length(CommerceItemModel.photo)),
                properties=size(RealEstateMedia, func.length(RealEstateMedia.image),
                                func.length(RealEstateMedia.thumbnail)),
                whatsapp=size(WhatsAppMedia, func.length(WhatsAppMedia.content)))


def snapshot(db, tid):
    tenant = business(db, tid)
    modules = get_enabled_module_codes(db, tid, tenant_slug=tenant.slug)
    config = get_tenant_module_config(db, tid, "CORE") or {}
    zone = business_zone(config["crm_timezone"]) if config.get("crm_timezone") else get_crm_timezone()
    now = datetime.now(zone)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=6)
    activity = events(db, [tid], ACTIVITY).filter(Audit.actor_user_id.isnot(None))
    last = activity.with_entities(func.max(Audit.created_at)).scalar()
    users = activity.filter(Audit.created_at.between(start.astimezone(timezone.utc), now.astimezone(timezone.utc))
                            ).with_entities(func.count(func.distinct(Audit.actor_user_id))).scalar()
    steps = progress(db, [tenant], [tid] if "COMMERCE" in modules else [],
                     [tid] if "REAL_ESTATE" in modules else [])[tid]
    usage = db.query(RateLimitModel.attempt_count).filter_by(bucket_key=advice_bucket(tid, now)).scalar()
    core = tenant.is_active and "CORE" in modules
    return dict(tenant_id=tid, settings=settings(tenant.subscription), today=now.date(), timezone=str(zone),
                modules=modules, active_users=active_count(db, tid), users_7d=users, adoption=steps["percent"],
                last_activity=last.replace(tzinfo=last.tzinfo or timezone.utc) if last else None,
                advice_used=usage or 0, advice_limit=DAILY_LIMIT, storage=file_usage(db, tid),
                intelligence_enabled=core and "COMMERCE" in modules and intelligence_permission(tenant),
                whatsapp_allowed=core and whatsapp_permitted(tenant), whatsapp_bound=tid in inbox_routes())
