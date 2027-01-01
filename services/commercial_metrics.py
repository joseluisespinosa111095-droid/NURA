"""Read-only, organization-scoped commercial metrics. Amounts are in MXN cents."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict
from sqlalchemy import case, func

from models import (AuditLogModel as Audit, CommercePayment as Payment, CommerceQuoteModel as Quote,
                    CommerceSale as Sale, UserModel)
from services.sales import average_ticket, outstanding_totals, period_totals

ReviewIntent = Literal["overview", "compare_sales", "compare_receipts", "previous_sales",
                       "previous_receipts", "today_sales", "today_receipts", "balances",
                       "conversion", "products", "team", "next_steps"]
REVIEW_INTENTS = frozenset(get_args(ReviewIntent))


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: ReviewIntent
    source: str
    as_of_utc: datetime
    timezone: str
    currency: Literal["MXN"] = "MXN"
    figures: dict[str, int | None]
    answer: str
    engine: Literal["local", "gemini"] = "local"
    advice: str | None = None
    ai_status: Literal["selected", "limit", "unavailable", "local"] | None = None
    remaining: int | None = None


def money(cents):
    return "$" + f"{cents // 100:,}.{cents % 100:02d} MXN"


def percentage(n, d):
    if not d:
        return None
    return int((Decimal(n) * 10000 / Decimal(d)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def month_start(now):
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def prior_cutoff(now, *, full=False):
    """Match the local day and wall clock, capped at the previous month's last instant."""
    end = (month_start(now).astimezone(timezone.utc) - timedelta(microseconds=1)).astimezone(now.tzinfo)
    if full or now.day > end.day:
        return end
    return now.replace(year=end.year, month=end.month, fold=0)


def conversion(db, tenant, start, cutoff):
    made, accepted, sold, pending, unlinked = db.query(
        func.count(Quote.id), func.count(case((Quote.status == "closed_won", 1))), func.count(Sale.id),
        func.count(case((Quote.status.in_(("quoted", "follow_up")), 1))),
        func.count(case(((Quote.status == "closed_won") & Sale.id.is_(None), 1)))
    ).select_from(Quote).outerjoin(Sale, (Sale.tenant_id == tenant) & (Sale.quote_id == Quote.id)
                                  & (Sale.created_at <= cutoff)).filter(
        Quote.tenant_id == tenant, Quote.created_at.between(start, cutoff)).one()
    return dict(quotes=made, accepted=accepted, converted=sold, open_quotes=pending,
                accepted_without_sale=unlinked, conversion_bp=percentage(sold, made))


def product_totals(db, tenant, start, cutoff):
    # Use the line snapshots on the sale, never today's catalog prices.
    totals = defaultdict(lambda: [0, 0])
    skipped = 0
    rows = db.query(Sale.lines, Sale.total).filter(Sale.tenant_id == tenant, Sale.created_at.between(start, cutoff))
    for lines, total in rows.yield_per(200):
        if not isinstance(lines, list) or not lines or not all(
            isinstance(x, dict) and isinstance(x.get("description"), str) and x["description"].strip()
            and type(x.get("subtotal")) is int and x["subtotal"] >= 0
            and type(x.get("quantity100")) is int and x["quantity100"] > 0 for x in lines
        ) or sum(x["subtotal"] for x in lines) != total:
            skipped += 1
            continue
        for item in lines:
            key = " ".join(item["description"].split())
            totals[key][0] += item["subtotal"]
            totals[key][1] += item["quantity100"]
    return totals, skipped


def top_products(db, tenant, start, cutoff, es):
    totals, skipped = product_totals(db, tenant, start, cutoff)
    result = ["Este mes · Hasta 5 conceptos por importe vendido" if es else
              "This month · Up to 5 items by sales value"]
    for label, (cents, units) in sorted(totals.items(), key=lambda row: (-row[1][0], row[0]))[:5]:
        qty = f"{units // 100:,}.{units % 100:02d}".rstrip("0").rstrip(".")
        result.append(f"{label[:80]} · {qty} {'uds.' if es else 'units'} · {money(cents)}")
    if not totals:
        result.append("Sin conceptos conciliados." if es else "No reconciled line items.")
    if skipped:
        result.append(f"Se excluyeron {skipped} ventas sin desglose verificable." if es else
                      f"Excluded {skipped} sales without a verifiable breakdown.")
    return result, dict(concepts=len(totals), excluded_sales=skipped)


def team_totals(db, tenant, start, cutoff):
    # Use the person recording each event. Do not infer the salesperson from the customer owner.
    events = db.query(Audit.event_type, Audit.resource_id, func.min(Audit.actor_user_id).label("actor"),
                      func.count(func.distinct(Audit.actor_user_id)).label("actors")).filter(
        Audit.tenant_id == tenant, Audit.outcome == "SUCCESS", Audit.event_type.in_(
            ["COMMERCE_SALE_REGISTERED", "COMMERCE_QUOTE_CREATED"])
    ).group_by(Audit.event_type, Audit.resource_id).subquery()
    by_actor = defaultdict(lambda: [0, 0, 0, 0])
    for model, code, event, slot in ((Quote, Quote.quote_number, "COMMERCE_QUOTE_CREATED", 0),
                                     (Sale, Sale.number, "COMMERCE_SALE_REGISTERED", 1)):
        actor = case((events.c.actors == 1, events.c.actor))
        query = db.query(actor, func.count(model.id)).select_from(model).outerjoin(
            events, (events.c.resource_id == code) & (events.c.event_type == event)
        ).filter(model.tenant_id == tenant, model.created_at.between(start, cutoff))
        if model is Sale:
            query = query.add_columns(func.sum(Sale.total))
        for uid, count, *amount in query.group_by(events.c.actors, events.c.actor):
            by_actor[uid][slot] += count
            if amount:
                by_actor[uid][2] += int(amount[0])
    for uid, amount in db.query(Payment.actor_id, func.sum(Payment.amount)).filter(
        Payment.tenant_id == tenant, Payment.created_at.between(start, cutoff)).group_by(Payment.actor_id):
        by_actor[uid][3] += int(amount)
    names = dict(db.query(UserModel.id, UserModel.full_name).filter(
        UserModel.tenant_id == tenant, UserModel.id.in_([i for i in by_actor if i is not None])).all())
    return by_actor, names


def team_activity(db, tenant, start, cutoff, es):
    by_actor, names = team_totals(db, tenant, start, cutoff)
    result = ["Este mes · Actividad de quien registró cada operación" if es else
              "This month · Activity by person recording each transaction"]
    for uid, (quotes, sales, amount, receipts) in sorted(
            by_actor.items(), key=lambda row: (-row[1][2], row[0] or 0))[:10]:
        name = names.get(uid) or ("Sin atribuir" if es else "Unattributed")
        result.append((f"{name} · {quotes} cotizaciones · {sales} ventas por {money(amount)} · cobros de {money(receipts)}"
                       if es else f"{name} · {quotes} quotes · {sales} sales for {money(amount)} · {money(receipts)} collected"))
    if not by_actor:
        result.append("Sin actividad registrada." if es else "No activity recorded.")
    if len(by_actor) > 10:
        result.append("Se muestran los primeros 10 por importe." if es else "Showing the first 10 by sales amount.")
    return result, dict(activity_groups=len(by_actor))


def comparison(db, tenant, now, key, es):
    tr = lambda a, b: a if es else b
    figures = {}
    prior = prior_cutoff(now)
    period = tr("Del 1 al ", "From the 1st through ")
    lines = [period + now.strftime("%d/%m/%Y %H:%M") + tr(" vs. del 1 al ", " vs. the 1st through ")
             + prior.strftime("%d/%m/%Y %H:%M")]
    for metric, label in [("sales", tr("Ventas", "Sales")), ("receipts", tr("Cobros", "Receipts"))]:
        if key.startswith("compare_") and key != "compare_" + metric:
            continue
        receipts = metric == "receipts"
        current = period_totals(db, tenant, now, receipts=receipts, split_prior=receipts)
        previous = period_totals(db, tenant, prior, receipts=receipts)
        change = percentage(current.month - previous.month, previous.month)
        figures.update({metric+"_cents":current.month, metric+"_prior_cents":previous.month,
                        metric+"_count":current.month_count, metric+"_prior_count":previous.month_count,
                        metric+"_change_bp":change})
        delta = f"{change/100:+.2f}%" if change is not None else tr("sin base porcentual", "no baseline")
        lines.append(f"{label} · {money(current.month)} ({current.month_count}) · {delta}")
        lines.append(tr("Periodo anterior · ", "Prior period · ") + f"{money(previous.month)} ({previous.month_count})")
        if receipts:
            figures["earlier_receipts_cents"] = current.prior_sales
            if current.prior_sales:
                lines.append(money(current.prior_sales) + tr(" corresponden a ventas anteriores.", " from prior sales."))
            continue
        ticket = figures["ticket_cents"] = average_ticket(current.month, current.month_count)
        prev = figures["prior_ticket_cents"] = average_ticket(previous.month, previous.month_count)
        if ticket is not None:
            line = tr("Ticket promedio · ", "Average sale · ") + money(ticket)
            if prev is not None:
                line += tr(" frente a ", " vs. ") + money(prev)
            lines.append(line)
        if current.month < previous.month:
            factors = []
            if current.month_count < previous.month_count:
                factors.append(tr("menos ventas", "fewer sales"))
            if ticket is not None and prev is not None and ticket < prev:
                factors.append(tr("menor ticket promedio", "a lower average sale"))
            if factors:
                lines.append(tr("El descenso coincide con ", "The decline coincides with ")
                             + tr(" y ", " and ").join(factors) + ".")
    return lines, figures


def review(db, tenant, question, now):
    if now.tzinfo is None:
        raise ValueError("A local business clock is required")
    key, es = question.intent, question.locale == "es"
    tr = lambda a, b: a if es else b
    cutoff = now.astimezone(timezone.utc)
    start = month_start(now).astimezone(timezone.utc)
    figures, lines = {}, []
    source = tr("Ventas", "Sales")
    if key == "products":
        lines, figures = top_products(db, tenant, start, cutoff, es)
    elif key == "team":
        lines, figures = team_activity(db, tenant, start, cutoff, es)
        source = tr("Actividad del equipo", "Team activity")
    elif key in ("today_sales", "today_receipts", "previous_sales", "previous_receipts"):
        previous, receipts = key.startswith("previous"), key.endswith("receipts")
        date = prior_cutoff(now, full=True) if previous else now
        values = period_totals(db, tenant, date, receipts=receipts)
        total, n = (values.month, values.month_count) if previous else (values.today, values.today_count)
        source = tr("Cobros", "Receipts") if receipts else source
        period = date.strftime("%m/%Y") if previous else tr("Hoy", "Today")
        lines.append(f"{source} · {period} · {money(total)} ({n})")
        figures = dict(total_cents=total, count=n)
        if not receipts and n:
            figures["ticket_cents"] = average_ticket(total, n)
            lines.append(tr("Ticket promedio de ", "Average sale of ") + money(figures["ticket_cents"]))
    else:
        broad = key in ("overview", "next_steps")
        if broad or key in ("compare_sales", "compare_receipts"):
            if key == "compare_receipts":
                source = tr("Cobros", "Receipts")
            lines, figures = comparison(db, tenant, now, key, es)
        if key == "balances" or broad:
            financial = outstanding_totals(db, tenant, now, include_month=True)
            balance, late = financial["balance"], financial["overdue"]
            figures.update(balance_cents=balance, overdue_cents=late,
                           new_balance_cents=financial["new_balance"])
            source = tr("Ventas y recibos", "Sales and receipts")
            lines.append(tr("Por cobrar en total · ", "Total outstanding · ") + money(balance)
                         + tr(" · Vencido ", " · Overdue ") + money(late))
            if key == "balances":
                lines.append(tr("Pendiente de ventas de este mes · ", "Outstanding on this month's sales · ")
                             + money(figures["new_balance_cents"]))
        if key == "conversion" or broad:
            cohort = conversion(db, tenant, start, cutoff)
            figures.update(cohort)
            source = tr("Resumen comercial", "Business summary") if broad else tr("Cotizaciones", "Quotes")
            n, rate = cohort["quotes"], cohort["conversion_bp"]
            lines.append((f"De {n} cotizaciones creadas este mes, {cohort['accepted']} aceptadas y "
                          f"{cohort['converted']} con venta." if es else
                          f"Of {n} quotes created this month, {cohort['accepted']} accepted and "
                          f"{cohort['converted']} with a sale."))
            if rate is not None:
                lines[-1] += tr(" Conversión ", " Conversion ") + f"{rate/100:.2f}%."
    return Review(intent=key, source=source, as_of_utc=cutoff, figures=figures,
                  timezone=getattr(now.tzinfo, "key", "UTC" if not now.utcoffset() else "Etc/GMT+7"),
                  answer="\n".join(lines))
