"""Commercial month-end snapshots in MXN cents, scoped to a single business."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from services.commercial_metrics import conversion, month_start, prior_cutoff, product_totals
from services.sales import average_ticket, outstanding_totals, period_totals
from models import CommercePayment


def cutoff_for(month, now):
    if month is None or month == now.strftime("%Y-%m"):
        return now
    year, number = map(int, month.split("-"))
    start = datetime(year, number, 1, tzinfo=now.tzinfo)
    if start > now or year < 1900:
        raise ValueError("Month outside reporting range")
    # Compute the next midnight locally before subtracting in UTC. DST can change mid-month.
    following = month_start(start + timedelta(days=32))
    return (following.astimezone(timezone.utc) - timedelta(microseconds=1)).astimezone(now.tzinfo)


def summary(db, tenant, end):
    sales = period_totals(db, tenant, end)
    receipts = period_totals(db, tenant, end, receipts=True, split_prior=True)
    cohort = conversion(db, tenant, sales.start_utc, end.astimezone(timezone.utc))
    return dict(month=end.strftime("%Y-%m"), through=end, sold=sales.month, sales=sales.month_count,
                ticket=average_ticket(sales.month, sales.month_count), collected=receipts.month,
                payments=receipts.month_count, earlier_sales=receipts.prior_sales,
                quotes=cohort["quotes"], converted=cohort["converted"], conversion_bp=cohort["conversion_bp"])


def report(db, tenant, cutoff, current):
    start = month_start(cutoff).astimezone(timezone.utc)
    end = cutoff.astimezone(timezone.utc)
    selected = summary(db, tenant, cutoff)
    previous = summary(db, tenant, prior_cutoff(cutoff, full=not current))
    methods = db.query(CommercePayment.method, func.sum(CommercePayment.amount)).filter(
        CommercePayment.tenant_id == tenant, CommercePayment.created_at.between(start, end)
    ).group_by(CommercePayment.method)
    amounts = {name: int(total) for name, total in methods}
    items, excluded = product_totals(db, tenant, start, end)
    products = [dict(name=name, amount=amount, quantity100=units) for name, (amount, units) in
                sorted(items.items(), key=lambda row: (-row[1][0], row[0]))]
    return dict(currency="MXN", timezone=str(cutoff.tzinfo), current=current, selected=selected,
                previous=previous, methods=amounts, products=products, excluded_sales=excluded,
                balances=outstanding_totals(db, tenant, cutoff, include_month=True))
