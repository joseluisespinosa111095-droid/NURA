"""Append-only, cumulative snapshots per local commercial day. All amounts in MXN cents."""
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import func, literal

from core.utils import get_crm_timezone
from models import CommerceCashClose as Close, CommercePayment as Payment, CommerceSale as Sale, UserModel
from services.audit import record_audit_event
from services.commerce import _as_utc
from services.sales import SaleError, lock_register

METHODS = ('cash', 'card', 'transfer', 'other')


def snapshot(db, tenant, day):
    tz = get_crm_timezone()
    start = datetime.combine(day, time.min, tz).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, tz).astimezone(timezone.utc)
    # One SQL statement so a sale and its initial payment cannot be split between reads.
    receipts = db.query(Payment.method, func.count(Payment.id), func.sum(Payment.amount)).filter(
        Payment.tenant_id == tenant, Payment.created_at >= start, Payment.created_at < end
    ).group_by(Payment.method)
    sales = db.query(func.count(Sale.id).label('count'), func.sum(Sale.total).label('total')).filter(
        Sale.tenant_id == tenant, Sale.created_at >= start, Sale.created_at < end).subquery()
    applied = db.query(func.sum(Payment.amount)).join(
        Sale, (Sale.tenant_id == Payment.tenant_id) & (Sale.id == Payment.sale_id)
    ).filter(Payment.tenant_id == tenant, Sale.created_at >= start, Sale.created_at < end,
             Payment.created_at < end).scalar_subquery()
    totals = db.query(literal('pending'), sales.c.count, func.coalesce(sales.c.total, 0)-func.coalesce(applied, 0))
    result = dict.fromkeys(METHODS, 0)
    result['receipts'] = 0
    for kind, count, amount in receipts.union_all(totals):
        result[kind] = int(amount)
        if kind == 'pending':
            result['sales'] = count
        else:
            result['receipts'] += count
    result['total'] = sum(result[key] for key in METHODS)
    return result


def history(db, tenant, day=None, before=None):
    query = db.query(Close, UserModel.full_name).join(
        UserModel, (UserModel.tenant_id == tenant) & (UserModel.id == Close.actor_id)
    ).filter(Close.tenant_id == tenant)
    if day:
        query = query.filter(Close.day == day)
    if before:
        query = query.filter(Close.id < before)
    return [dict(id=c.id, day=c.day, revision=c.revision, at=_as_utc(c.created_at),
                 actor=name or f'Usuario {c.actor_id}', counted=c.counted,
                 difference=c.counted-c.snapshot['cash'],
                 correction_reason=c.snapshot.get('_correction_reason'),
                 zone=c.snapshot.get('_zone'),
                 amounts={k:v for k,v in c.snapshot.items() if not k.startswith('_')})
            for c, name in query.order_by(Close.id.desc()).limit(1 if day else 30)]


def save_close(db, user, payload):
    tenant = user.tenant_id
    lock_register(db, tenant, closing=True)
    now = datetime.now(timezone.utc)
    if payload.day != now.astimezone(get_crm_timezone()).date():
        raise SaleError('Cambió el día. Actualiza el corte.')
    amounts = snapshot(db, tenant, payload.day)
    previous = history(db, tenant, day=payload.day)
    revision = previous[0]['revision'] if previous else 0
    if amounts != payload.expected or revision != payload.revision:
        raise SaleError('El corte cambió. Actualiza los movimientos.')
    recount = bool(previous and previous[0]['amounts'] == amounts)
    reason = payload.correction_reason
    if recount:
        if previous[0]['counted'] == payload.counted:
            raise SaleError('Ese recuento ya está registrado.')
        if not reason:
            raise SaleError('Selecciona el motivo de la corrección.', 422)
    elif reason:
        raise SaleError('Revisa los movimientos antes de corregir el efectivo.')
    # Keep metadata alongside the immutable snapshot, outside the numeric API contract.
    stored = dict(amounts, _zone=getattr(get_crm_timezone(), 'key', 'Etc/GMT+7'))
    audit = {'day': payload.day.isoformat(), 'revision': revision + 1,
             'difference_cents': payload.counted - amounts['cash'], 'zone': stored['_zone']}
    if recount:
        stored['_correction_reason'] = reason
        audit.update(correction_reason=reason, previous_close_id=previous[0]['id'],
                     previous_counted_cents=previous[0]['counted'], counted_cents=payload.counted)
    close = Close(tenant_id=tenant, actor_id=user.id, day=payload.day, created_at=now,
                  counted=payload.counted, snapshot=stored, revision=revision+1)
    db.add(close)
    db.flush()  # Unique day/revision prevents simultaneous duplicate closes.
    record_audit_event(db, 'COMMERCE_CASH_CLOSED', 'commerce_cash_close', 'SUCCESS', actor=user,
                       resource_id=str(close.id), details=audit,
                       commit=False)
    return history(db, tenant, day=payload.day)[0]
