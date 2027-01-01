"""Commercial month-end snapshots in MXN cents, scoped to a single business."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func

from services.commercial_metrics import conversion, month_start, percentage, prior_cutoff, product_totals, team_totals
from services.sales import average_ticket, outstanding_totals, period_totals
from models import CommercialGoal, CommercePayment, CommerceQuoteModel, CommerceSale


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
    annual = summary(db, tenant, annual_cutoff(cutoff, current))
    history = timeline(db, tenant, cutoff, selected)
    sellers = seller_rows(db, tenant, start, end)
    methods = db.query(CommercePayment.method, func.sum(CommercePayment.amount)).filter(
        CommercePayment.tenant_id == tenant, CommercePayment.created_at.between(start, end)
    ).group_by(CommercePayment.method)
    amounts = {name: int(total) for name, total in methods}
    items, excluded = product_totals(db, tenant, start, end)
    products = [dict(name=name, amount=amount, quantity100=units) for name, (amount, units) in
                sorted(items.items(), key=lambda row: (-row[1][0], row[0]))]
    return dict(currency="MXN", timezone=str(cutoff.tzinfo), current=current, selected=selected,
                annual=annual, history=history, sellers=sellers, goals=history[-1]["goals"],
                changes={key: changes(selected, base) for key, base in
                         (("previous", previous), ("annual", annual))},
                previous=previous, methods=amounts, products=products, excluded_sales=excluded,
                balances=outstanding_totals(db, tenant, cutoff, include_month=True))


def annual_cutoff(cutoff, current):
    # Start from the following month to handle both directions of a leap-year comparison.
    following = month_start(month_start(cutoff) + timedelta(days=32))
    last = prior_cutoff(following.replace(year=following.year - 1), full=True)
    if not current or cutoff.day > last.day:
        return last
    return cutoff.replace(year=last.year, fold=0)


def changes(selected, base):
    result = {key: percentage(selected[key] - base[key], base[key]) if base[key] else None
              for key in ("sold", "ticket", "collected", "sales", "payments", "quotes", "converted")}
    now, before = selected["conversion_bp"], base["conversion_bp"]
    result["conversion_bp"] = now - before if now is not None and before is not None else None
    return result


def seller_rows(db, tenant, start, end):
    totals, names = team_totals(db, tenant, start, end)
    rows = []
    for actor, (quotes, sales, sold, collected) in totals.items():
        name = (names.get(actor) or f"#{actor}") if actor in names else None
        rows.append(dict(name=name, quotes=quotes, sales=sales, sold=sold,
                         ticket=average_ticket(sold, sales), collected=collected))
    return sorted(rows, key=lambda row: (-row["sold"], -row["collected"], row["name"] or ""))


def _bucket(timestamp, utc):
    return case(*[(timestamp < end, i) for i, end in enumerate(utc[1:])], else_=11)


def _closed_months(db, tenant, cutoff):
    """11 completed months, grouped by business-local boundaries in two queries."""
    starts = [month_start(cutoff)]
    for _ in range(11):
        starts.insert(0, month_start(prior_cutoff(starts[0], full=True)))
    utc = [d.astimezone(timezone.utc) for d in starts]
    rows = [dict(month=d.strftime("%Y-%m"), sold=0, sales=0, collected=0, payments=0,
                 quotes=0, converted=0) for d in starts[:-1]]

    for model, field, amount, count in (
        (CommerceSale, CommerceSale.total, "sold", "sales"),
        (CommercePayment, CommercePayment.amount, "collected", "payments"),
    ):
        pos = _bucket(model.created_at, utc)
        grouped = db.query(pos, func.sum(field), func.count(model.id)).filter(
            model.tenant_id == tenant, model.created_at >= utc[0], model.created_at < utc[-1])
        for i, total, n in grouped.group_by(pos):
            rows[i].update({amount: int(total), count: n})

    return rows, utc


def _goal_progress(goal, row):
    progress = dict(revision=goal.revision if goal else 0)
    for key in ("sold", "collected"):
        target = getattr(goal, key, None)
        progress[key] = target
        progress[key + "_bp"] = percentage(row[key], target)
    return progress


def home_progress(db, tenant, now, sales):
    """Reuse the dashboard cutoff and current totals. No seller, product or quote queries."""
    rows, _ = _closed_months(db, tenant, now)
    history = [{k: row[k] for k in ("month", "sold", "collected")} for row in rows]
    current = dict(month=now.strftime("%Y-%m"), sold=sales["sold_month"], collected=sales["received_month"])
    history.append(current)
    goal = db.get(CommercialGoal, (tenant, current["month"]))
    return dict(history=history, goals=_goal_progress(goal, current))


def timeline(db, tenant, cutoff, selected):
    """Aggregate the 11 closed months in three queries. Reuse the exact selected cutoff."""
    rows, utc = _closed_months(db, tenant, cutoff)
    # A later sale must not retroactively convert a quote at the earlier month's close.
    quote, sale = CommerceQuoteModel, CommerceSale
    pos = _bucket(quote.created_at, utc)
    close = case(*[(quote.created_at < end, end) for end in utc[1:]], else_=utc[-1])
    cohorts = db.query(pos, func.count(quote.id), func.count(sale.id)).select_from(quote).outerjoin(
        sale, (sale.tenant_id == tenant) & (sale.quote_id == quote.id) & (sale.created_at < close)
    ).filter(quote.tenant_id == tenant, quote.created_at >= utc[0], quote.created_at < utc[-1])
    for i, made, sold in cohorts.group_by(pos):
        rows[i].update(quotes=made, converted=sold)
    rows.append({key: selected[key] for key in rows[0]})
    goals = {g.month: g for g in db.query(CommercialGoal).filter(
        CommercialGoal.tenant_id == tenant, CommercialGoal.month.between(rows[0]["month"], selected["month"]))}
    for row in rows:
        goal = goals.get(row["month"])
        row["ticket"] = average_ticket(row["sold"], row["sales"])
        row["conversion_bp"] = percentage(row["converted"], row["quotes"])
        row["goals"] = _goal_progress(goal, row)
    return rows
