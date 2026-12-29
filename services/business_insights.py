"""Owner-only, read-only answers. No chat history, provider calls or model-generated queries."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import BigInteger, case, cast, func, select

from models import CommerceQuoteModel as Quote, CustomerModel, LeadModel
from services.intelligence import accepted_candidates
from services.sales import average_ticket, period_totals
from services.commercial_metrics import REVIEW_INTENTS, ReviewIntent, money as _money, review

MoneyIntent = Literal["sales_mtd", "receipts_mtd", "accepted_unconverted"]
Intent = MoneyIntent | ReviewIntent | Literal["recent_customers", "total_customers", "daily_brief"]


class BusinessQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Intent
    locale: Literal["es", "en"] = "es"


class DirectoryCountAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["total_customers"]
    source: Literal["directory"] = "directory"
    scope: Literal["all_records"] = "all_records"
    as_of_utc: datetime
    timezone: str
    count: int = Field(ge=0)
    answer: str
    action: Literal["customers"] = "customers"
    engine: Literal["local"] = "local"


class RecentCustomersAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["recent_customers"]
    source: Literal["customers"] = "customers"
    scope: Literal["seven_local_days"] = "seven_local_days"
    start_utc: datetime
    as_of_utc: datetime
    timezone: str
    count: int = Field(ge=0)
    active_count: int = Field(ge=0)
    answer: str
    action: Literal["customers"] = "customers"
    engine: Literal["local"] = "local"


class BusinessAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: MoneyIntent
    source: Literal["commerce_sales", "commerce_payments", "accepted_quotes"]
    scope: Literal["month_to_date", "current"]
    start_utc: datetime | None
    as_of_utc: datetime
    timezone: str
    currency: Literal["MXN"] = "MXN"
    count: int = Field(ge=0)
    amount_cents: int = Field(ge=0)
    ticket_cents: int | None = Field(default=None, ge=0)
    prior_sales_cents: int | None = Field(default=None, ge=0)
    references: list[str] = Field(default_factory=list, max_length=5)
    answer: str
    action: Literal["sales", "receipts", "quotes_to_review"]
    engine: Literal["local"] = "local"


def business_answer(db, tenant, question, now):
    """Never substitute a missing read with a zero. Quotes describe current status."""
    if now.tzinfo is None:
        raise ValueError("Missing business timezone")
    intent = question.intent
    if intent == "daily_brief":
        raise ValueError("Daily briefs require an authorized queue viewer")
    if intent in REVIEW_INTENTS:
        return review(db, tenant, question, now)
    es = question.locale == "es"
    common = dict(intent=intent, as_of_utc=now.astimezone(timezone.utc),
                  timezone=getattr(now.tzinfo, "key", "UTC" if not now.utcoffset() else "Etc/GMT+7"))
    if intent == "total_customers":
        # Mirror /api/directory without paging or fetching any personal fields.
        # One snapshot ensures a conversion cannot be counted twice.
        customers = select(func.count(CustomerModel.id)).where(CustomerModel.tenant_id == tenant)
        unlinked = select(func.count(LeadModel.id)).where(
            LeadModel.tenant_id == tenant, LeadModel.converted_customer_id.is_(None))
        count = db.scalar(select(customers.scalar_subquery() + unlinked.scalar_subquery()))
        if es:
            answer = ("Tienes 1 cliente registrado." if count == 1
                      else f"Tienes {count} clientes registrados.")
        else:
            answer = ("You have 1 registered customer." if count == 1
                      else f"You have {count} registered customers.")
        return DirectoryCountAnswer(**common, count=count, answer=answer)
    if intent == "recent_customers":
        start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        start = start.astimezone(timezone.utc)
        count, active = db.query(
            func.count(CustomerModel.id),
            func.count(case((CustomerModel.status == "ACTIVE", 1))),
        ).filter(CustomerModel.tenant_id == tenant, CustomerModel.created_at >= start,
                 CustomerModel.created_at <= common["as_of_utc"]).one()
        answer = (f"Clientes registrados en los últimos 7 días, incluido hoy: {count}. Activos: {active}."
                  if es else f"Customers added in the last 7 days, including today: {count}. Active: {active}.")
        return RecentCustomersAnswer(**common, start_utc=start, count=count,
                                     active_count=active, answer=answer)
    if intent == "accepted_unconverted":
        # Quotes store decimal pesos. Window totals include every eligible quote,
        # even though only the first five folios are returned to the owner.
        cents = cast(func.round(Quote.total_amount * 100), BigInteger)
        rows = accepted_candidates(
            db, tenant, Quote.quote_number, func.count(Quote.id).over(), func.sum(cents).over()
        ).order_by(Quote.id).limit(5).all()
        n, total = (rows[0][1], int(rows[0][2])) if rows else (0, 0)
        answer = (f"Cotizaciones aceptadas sin venta: {n}. Valor potencial: {_money(total)}."
                  if es else f"Accepted quotes without a sale: {n}. Potential value: {_money(total)}.")
        return BusinessAnswer(**common, scope="current", start_utc=None, source="accepted_quotes",
                              count=n, amount_cents=total, references=[r[0] for r in rows],
                              answer=answer, action="quotes_to_review")

    receipts = intent == "receipts_mtd"
    stats = period_totals(db, tenant, now, receipts=receipts, split_prior=receipts)
    n, amount = stats.month_count, _money(stats.month)
    common.update(scope="month_to_date", start_utc=stats.start_utc, count=n, amount_cents=stats.month)
    if receipts:
        prior = _money(stats.prior_sales)
        answer = (f"Este mes cobraste {amount}. Recibos: {n}. De ventas anteriores: {prior}."
                  if es else f"This month you collected {amount}. Receipts: {n}. From earlier sales: {prior}.")
        return BusinessAnswer(**common, source="commerce_payments", action="receipts",
                              prior_sales_cents=stats.prior_sales, answer=answer)

    # Round half a cent up using only integer operations. No ticket when n == 0.
    ticket = average_ticket(stats.month, n)
    answer = (f"Este mes vendiste {amount}. Ventas registradas: {n}."
              if es else f"This month you sold {amount}. Sales recorded: {n}.")
    if ticket is not None:
        answer += (f" Ticket promedio de {_money(ticket)}." if es else f" Average sale of {_money(ticket)}.")
    return BusinessAnswer(**common, source="commerce_sales", action="sales",
                          ticket_cents=ticket, answer=answer)
