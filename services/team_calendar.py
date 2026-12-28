"""Team scheduling. Times in the API are local minutes from midnight. Stored visits are UTC."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, or_

from core.utils import crm_wall_time_utc, get_crm_timezone
from models import CalendarSettingsModel, InteractionModel, LeadModel, TenantModel, UserModel

Minute = Annotated[int, Field(strict=True, ge=0, le=1440, multiple_of=15)]
Provider = Annotated[int, Field(strict=True, gt=0, le=2147483647)]


class WorkDay(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    open: bool
    start: Minute
    end: Minute
    pause_start: Minute | None = None
    pause_end: Minute | None = None

    @model_validator(mode="after")
    def valid_hours(self):
        if self.start >= self.end:
            raise ValueError("Revisa la hora de apertura y cierre.")
        a, b = self.pause_start, self.pause_end
        if a is not None or b is not None:
            if a is None or b is None or not self.start < a < b < self.end:
                raise ValueError("La pausa debe quedar dentro del horario de atención.")
        return self


class CalendarSettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: int = Field(ge=0)
    provider_ids: list[Provider] = Field(min_length=1)
    week: list[WorkDay] = Field(min_length=7, max_length=7)
    acknowledge: bool = False


def acquire(db, tenant):
    # All bookings, reschedules, cancellations and settings changes take the same
    # tenant lock BEFORE reading availability, including the first empty day.
    db.query(TenantModel.id).filter_by(id=tenant).with_for_update(key_share=True).one()
    return db.get(CalendarSettingsModel, tenant, populate_existing=True)


def guard_manual(db, tenant, when, kind):
    if when and kind == "MEETING" and db.get(CalendarSettingsModel, tenant):
        raise HTTPException(409, "Usa Agendar cita para elegir quién atiende y verificar la duración.")


def names(db, tenant, active=False, lock=False):
    users = db.query(UserModel.id, UserModel.full_name).filter(
        UserModel.tenant_id == tenant, UserModel.is_superadmin.is_(False))
    if active:
        users = users.filter(UserModel.is_active.is_(True))
    users = users.order_by(UserModel.id)
    if lock:
        users = users.with_for_update(read=True)
    labels = {uid: (name or "").strip() or f"Usuario {uid}" for uid, name in users}
    counts = Counter(name.casefold() for name in labels.values())
    return {uid: name if counts[name.casefold()] == 1 else f"{name} · #{uid}"
            for uid, name in labels.items()}


def public_config(db, tenant, settings, admin=False):
    users = names(db, tenant, active=True)
    enabled = settings.provider_ids if settings else []
    result = dict(
        revision=settings.revision if settings else 0,
        timezone=str(get_crm_timezone()),
        week=settings.week if settings else [],
        providers=[dict(id=uid, name=users[uid]) for uid in enabled if uid in users],
    )
    if admin:
        result["users"] = [dict(id=uid, name=name) for uid, name in users.items()]
    return result


def local(when):
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(get_crm_timezone())


def fits(row, start, duration):
    end = start + duration
    return (row["open"] and row["start"] <= start and end <= row["end"]
            and (row.get("pause_start") is None or end <= row["pause_start"] or start >= row["pause_end"]))


def pending(db, tenant, since, until=None):
    """Include older lead-only meetings, without double-counting mirrored reminders."""
    i, l = InteractionModel, LeadModel
    rows = db.query(i).filter(
        i.tenant_id == tenant, i.next_follow_up_at >= since,
        or_(i.next_follow_up_type == "MEETING",
            and_(i.next_follow_up_type.is_(None), i.interaction_type == "MEETING")))
    leads = db.query(l).filter(l.tenant_id == tenant, l.next_follow_up_at >= since,
                               l.next_follow_up_type == "MEETING", l.stage.notin_(["LOST", "CONVERTED"]))
    if until is not None:
        rows = rows.filter(i.next_follow_up_at < until)
        leads = leads.filter(l.next_follow_up_at < until)
    mirrored = set()
    for item in rows:
        stamp = local(item.next_follow_up_at)
        if item.lead_id:
            mirrored.add((item.lead_id, stamp))
        yield item.id, stamp, item.duration_minutes or 30, item.assigned_user_id, item.lead_id, item.customer_id
    for lead in leads:
        stamp = local(lead.next_follow_up_at)
        if (lead.id, stamp) not in mirrored:
            yield None, stamp, 30, None, lead.id, None


def change_settings(db, tenant, payload):
    row = acquire(db, tenant)
    if (row.revision if row else 0) != payload.revision:
        raise HTTPException(409, "El horario cambió. Vuelve a abrir la configuración.")
    people = names(db, tenant, active=True, lock=True)
    selected = set(payload.provider_ids)
    if len(selected) != len(payload.provider_ids) or not selected.issubset(people):
        raise HTTPException(422, "Selecciona integrantes activos del negocio sin repetir.")
    week = [d.model_dump() for d in payload.week]
    if not any(d["open"] for d in week):
        raise HTTPException(422, "Abre al menos un día de la semana.")
    affected = sum(uid not in selected or not fits(week[stamp.weekday()], stamp.hour*60 + stamp.minute, duration)
                   for _, stamp, duration, uid, _, _ in pending(db, tenant, datetime.now(timezone.utc)))
    if affected and not payload.acknowledge:
        raise HTTPException(409, {"code": "REVIEW_BOOKINGS", "count": affected})
    if not row:
        row = CalendarSettingsModel(tenant_id=tenant)
        db.add(row)
    row.revision = payload.revision + 1
    row.week = week
    row.provider_ids = payload.provider_ids
    db.flush()
    return row, affected


def blocked(db, tenant, day: date, lead_id=None, customer_id=None, ignore_id=None,
            *, moving_reminder=False):
    # Block complete quarter-hours at DST transitions and for non-aligned old visits.
    midnight = datetime.combine(day, time.min, tzinfo=get_crm_timezone())
    result = []
    if midnight.utcoffset() != (midnight + timedelta(days=1)).utcoffset():
        for start in range(0, 1440, 15):
            wall = midnight.replace(tzinfo=None) + timedelta(minutes=start)
            try:
                a = crm_wall_time_utc(wall)
                b = crm_wall_time_utc(wall + timedelta(minutes=15))
                if b - a == timedelta(minutes=15):
                    continue
            except ValueError:
                pass
            result.append(dict(start=start, end=start+15, clock_change=True))
    if lead_id and not customer_id:
        customer_id = db.query(LeadModel.converted_customer_id).filter_by(tenant_id=tenant, id=lead_id).scalar()
    for key, stamp, duration, uid, lead, customer in pending(
            db, tenant, (midnight - timedelta(hours=2)).astimezone(timezone.utc),
            (midnight + timedelta(days=1)).astimezone(timezone.utc)):
        same = bool((lead_id and lead == lead_id) or (customer_id and customer == customer_id))
        if key is not None and key == ignore_id and same:
            continue
        # A legacy lead can have a sole reminder without an interaction.
        # Only that lead's own reminder can be moved in place.
        if key is None and moving_reminder and lead_id and lead == lead_id:
            continue
        start = (stamp.date() - day).days*1440 + stamp.hour*60 + stamp.minute
        end = start + duration + int(bool(stamp.second or stamp.microsecond))
        if end > 0:
            result.append(dict(start=start, end=end, provider=uid, client=same))
    return sorted(result, key=lambda x: x["start"])


def assignment(item):
    if not item or not item.assigned_user_id:
        return {}
    return dict(assigned_user_id=item.assigned_user_id, duration_minutes=item.duration_minutes,
                service_name=item.service_name)


def describe(fields, people):
    if not fields:
        return {}
    return {**fields, "provider_name": people.get(fields["assigned_user_id"], "Sin asignar")}


def reserve(db, tenant, settings, when, payload, lead=None, customer=None, previous=None, *, moving=False):
    """Called within the transaction holding acquire(). Never trust a browser's free slot."""
    original = assignment(previous)
    if not settings:
        if payload.assigned_user_id or payload.duration_minutes or payload.service_name:
            raise HTTPException(409, "Configura el horario y el equipo antes de asignar citas.")
        return {}
    uid = payload.assigned_user_id or original.get("assigned_user_id")
    duration = payload.duration_minutes or original.get("duration_minutes")
    if not uid or uid not in settings.provider_ids or not duration:
        raise HTTPException(422, "Selecciona quién atiende y la duración de la cita.")
    provider = db.query(UserModel.id, UserModel.full_name).filter_by(
        tenant_id=tenant, id=uid, is_active=True, is_superadmin=False).with_for_update(read=True).first()
    if not provider:
        raise HTTPException(409, "Este integrante ya no está disponible. Actualiza la agenda.")
    at = local(when)
    start = at.hour*60 + at.minute
    if (when <= datetime.now(timezone.utc) or at.minute % 15 or at.second or at.microsecond
            or not 2020 <= at.year <= 2100):
        raise HTTPException(422, "Elige una hora futura en intervalos de 15 minutos.")
    if not fits(settings.week[at.weekday()], start, duration):
        raise HTTPException(422, "La cita debe caber completa dentro del horario y fuera de las pausas.")
    for slot in blocked(db, tenant, at.date(), lead.id if lead else None,
                        customer.id if customer else None, previous.id if previous else None,
                        moving_reminder=moving and previous is None):
        if slot["end"] <= start or slot["start"] >= start + duration:
            continue
        if slot.get("clock_change"):
            raise HTTPException(422, "La cita coincide con un cambio de hora.")
        if slot["client"]:
            raise HTTPException(409, "El cliente ya tiene una cita en ese intervalo.")
        if slot["provider"] in (None, uid):
            raise HTTPException(409, "Ese intervalo ya no está libre. Elige otro horario.")
    service = payload.service_name if payload.service_name is not None else original.get("service_name")
    return dict(assigned_user_id=uid, duration_minutes=duration, service_name=(service or "").strip() or None)
