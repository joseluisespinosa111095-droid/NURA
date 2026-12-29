"""Owner briefing, built from the same authorized queue and periods as My Day and My business."""
from collections import Counter
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.utils import get_crm_timezone
from services.commercial_metrics import money, percentage, prior_cutoff
from services.daily_queue import get_daily_queue
from services.sales import outstanding_totals, period_totals


class Priority(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: Literal["accepted", "quotes", "due", "collections", "cooling", "recover"]
    title: str
    why: str


class DailyBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["daily_brief"] = "daily_brief"
    engine: Literal["local"] = "local"
    currency: Literal["MXN"] = "MXN"
    timezone: str
    as_of_utc: datetime
    source: str
    total: int = Field(ge=0)
    sales_today: int = Field(ge=0)
    sales_month: int = Field(ge=0)
    sales_prior: int = Field(ge=0)
    sales_change_bp: int | None
    receipts_today: int = Field(ge=0)
    receipts_month: int = Field(ge=0)
    balance: int = Field(ge=0)
    overdue: int = Field(ge=0)
    accepted: int = Field(ge=0)
    accepted_cents: int = Field(ge=0)
    follow_ups: int = Field(ge=0)
    actions: list[Priority] = Field(max_length=3)
    answer: str


# Each entry opens an existing My Day filter. Counts refer only to the matching reason.
def priorities(queue, now, es):
    def tr(a, b):
        return a if es else b

    def group(row):
        if row["key"].startswith("accepted:"):
            return "accepted"
        if row["segment"]:
            return row["segment"]
        if row["reason"] in ("payment_late", "payment_today", "upcoming"):
            return "collections"
        return "cooling" if row["reason"] == "idle" else "due"

    ranked = queue["priorities"]
    counts = Counter((group(r), r["reason"]) for r in ranked)
    contacts = sum(n for (g, _), n in counts.items() if g in ("recover", "due", "cooling"))
    actions, seen = [], set()
    for row in ranked:
        reason, target = row["reason"], group(row)
        # An accepted quote is also in the quotes filter. Surface only the highest
        # ranked quote action. Do not displace a different task with a duplicate.
        family = "quotes" if target == "accepted" else target
        if family in seen:
            continue
        seen.add(family)
        n = counts[target, reason]
        if target == "accepted":
            title = tr("Revisa las ventas por registrar", "Review potential sales")
            why = (tr("Ya hubo una cita atendida", "Linked visit attended") if reason == "attended"
                   else tr("Cotizaciones aceptadas sin venta", "Accepted quotes without a sale"))
        elif target == "quotes":
            title = tr("Da seguimiento a las cotizaciones", "Follow up on quotes")
            why = {
                "overdue": tr("Seguimiento atrasado", "Overdue follow-up"),
                "expiry": tr("Próximas a vencer", "Expiring soon"),
                "quote_idle": tr("Sin avances en 72 horas", "No progress in 72 hours"),
            }.get(reason, tr("Seguimiento para hoy", "Due for follow-up today"))
        elif target == "collections":
            title = tr("Revisa la cobranza", "Review collections")
            why = {
                "payment_late": tr("Cuentas con cuotas vencidas", "Accounts with overdue payments"),
                "payment_today": tr("Cuentas con pago para hoy", "Accounts due today"),
                "upcoming": tr("Cuentas con próximos vencimientos", "Accounts due soon"),
            }[reason]
        elif target == "recover":
            title = tr("Retoma el contacto", "Reconnect with customers")
            why = {
                "missed": tr("Citas sin asistencia ni nueva fecha", "Missed visits without rebooking"),
                "after_visit": tr("Visitas sin venta ni seguimiento", "Visits without sale or follow-up"),
                "return": tr("Clientes sin compras recientes", "Customers without recent purchases"),
            }[reason]
        elif target == "cooling":
            title = tr("Retoma los casos pendientes", "Revisit inactive cases")
            why = tr("Sin contacto en 72 horas", "No contact in 72 hours")
        elif reason in ("meeting_soon", "meeting"):
            title = tr("Prepara tu próxima cita", "Prepare for your next appointment")
            at = datetime.fromisoformat(row["at"]).astimezone(now.tzinfo).strftime("%H:%M")
            why = (tr("En la próxima hora", "Within the hour") if reason == "meeting_soon"
                   else tr("Hoy", "Today")) + " · " + at
        else:
            title = tr("Revisa citas y seguimientos", "Review appointments and follow-ups")
            why = (tr("Pendientes atrasados", "Overdue items") if reason == "overdue"
                   else tr("Programados para hoy", "Scheduled for today"))
        if reason not in ("meeting", "meeting_soon"):
            why += " · " + str(n)
        actions.append(Priority(target=target, title=title, why=why))
        if len(actions) == 3:
            break
    return actions, contacts


def daily_brief(db, user, modules, locale):
    tenant = user.tenant_id
    queue = get_daily_queue(db, tenant_id=tenant, viewer=user, enabled_modules=modules)
    cutoff = datetime.fromisoformat(queue["generated_at"])
    now = cutoff.astimezone(get_crm_timezone())
    sales = period_totals(db, tenant, now)
    prior = period_totals(db, tenant, prior_cutoff(now))
    delta = percentage(sales.month - prior.month, prior.month)
    receipts = period_totals(db, tenant, now, receipts=True)
    outstanding = outstanding_totals(db, tenant, now)
    balance, late = outstanding["balance"], outstanding["overdue"]
    summary = queue["brief"]
    es = locale == "es"
    actions, follow_ups = priorities(queue, now, es)
    accepted, potential = summary["accepted"], summary["accepted_cents"]
    trend = f"{delta/100:+.2f}%" if delta is not None else ("sin base porcentual" if es else "no baseline")
    if es:
        lines = [
            f"Hoy · Ventas {money(sales.today)} · Cobros {money(receipts.today)}",
            f"Ventas del mes {money(sales.month)} ({trend} frente al mismo tramo del mes anterior).",
            f"Por cobrar {money(balance)}, de los cuales {money(late)} están vencidos.",
            f"Cotizaciones aceptadas sin venta · {accepted} ({money(potential)} potenciales).",
            f"Citas y seguimientos · {follow_ups}",
        ]
    else:
        lines = [
            f"Today · Sales {money(sales.today)} · Receipts {money(receipts.today)}",
            f"Month-to-date sales {money(sales.month)} ({trend} vs. the same period last month).",
            f"Outstanding {money(balance)}, including {money(late)} overdue.",
            f"Accepted quotes without sales · {accepted} ({money(potential)} potential).",
            f"Appointments and follow-ups · {follow_ups}",
        ]
    if not actions:
        lines.append("Sin pendientes en Tu Día." if es else "No tasks in My Day.")
    for index, action in enumerate(actions, 1):
        lines.append(f"{index}. {action.title} · {action.why}")
    return DailyBrief(
        as_of_utc=cutoff, timezone=getattr(now.tzinfo, "key", "UTC" if not now.utcoffset() else "Etc/GMT+7"),
        source="Resumen del día" if es else "Daily briefing", total=summary["total"],
        sales_today=sales.today, sales_month=sales.month, sales_prior=prior.month, sales_change_bp=delta,
        receipts_today=receipts.today, receipts_month=receipts.month,
        balance=balance, overdue=late, accepted=accepted, accepted_cents=potential,
        follow_ups=follow_ups, actions=actions, answer="\n".join(lines))
