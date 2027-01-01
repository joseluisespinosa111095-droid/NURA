"""Choose among grounded actions. Only closed-vocabulary labels can cross the provider boundary."""
from datetime import datetime, timedelta, timezone

from google.genai import types
from sqlalchemy import text

from core.config import logger
from core.security import hash_token
from models import SessionModel, UserModel
from services.commercial_metrics import money
from services.external.gemini import get_gemini_client, resolve_gemini_model_candidates
from services.modules import business_insights_enabled, get_enabled_module_codes

DAILY_LIMIT = 20
ACTIONS = {
    "collect_overdue": ("Revisa las cuotas vencidas y confirma el último abono antes de contactar al cliente.",
                        "Review overdue installments and verify the latest payment before contacting the customer."),
    "close_accepted": ("Revisa las cotizaciones aceptadas que aún no tienen una venta vinculada.",
                       "Review accepted quotes that still have no linked sale."),
    "review_quotes": ("Abre las cotizaciones del mes y comprueba cuáles necesitan seguimiento.",
                      "Check which of this month's quotes need follow-up."),
    "compare_items": ("Compara los conceptos vendidos y los descuentos para entender el cambio del ticket.",
                      "Compare sold items and discounts to investigate the change in average sale."),
    "recover_volume": ("Revisa en Tu Día los seguimientos pendientes antes de buscar clientes nuevos.",
                       "Check outstanding follow-ups in My Day before looking for new customers."),
    "check_balances": ("Revisa los próximos vencimientos antes de programar recordatorios.",
                       "Review upcoming due dates before scheduling reminders."),
    "review_mix": ("Revisa los conceptos con mayor importe vendido para planear tu próxima oferta.",
                   "Review your highest-revenue items to plan your next offer."),
}


def choices(metrics):
    choices = []
    if metrics["overdue_cents"]:
        choices.append("collect_overdue")
    if metrics["accepted_without_sale"]:
        choices.append("close_accepted")
    if metrics["open_quotes"]:
        choices.append("review_quotes")
    if metrics["sales_count"] < metrics["sales_prior_count"]:
        choices.append("recover_volume")
    if metrics["ticket_cents"] and metrics["prior_ticket_cents"] and metrics["ticket_cents"] < metrics["prior_ticket_cents"]:
        choices.append("compare_items")
    if metrics["balance_cents"] > metrics["overdue_cents"]:
        choices.append("check_balances")
    if metrics["sales_count"]:
        choices.append("review_mix")
    return tuple(choices)


def indicators(metrics):
    result = []
    for name, current, previous in (
        ("sales", "sales_cents", "sales_prior_cents"),
        ("transactions", "sales_count", "sales_prior_count"),
        ("ticket", "ticket_cents", "prior_ticket_cents"),
        ("receipts", "receipts_cents", "receipts_prior_cents"),
    ):
        a, b = metrics[current], metrics[previous]
        if a is None or not b:
            continue
        result.append(name + ("_down" if a < b else "_up" if a > b else "_flat"))
    return tuple(result)


def advice_bucket(tenant, now):
    return f"INTELLIGENCE:ADVICE:{tenant}:{now.date().isoformat()}"


def reserve(db, tenant, now):
    # The day is part of the key. The conditional upsert serializes all owner sessions
    # and workers. Expiration is for cleanup only and must not end the quota early.
    utc = now.astimezone(timezone.utc)
    key = advice_bucket(tenant, now)
    used = db.execute(text("""
        INSERT INTO rate_limits (bucket_key, attempt_count, window_started_at, window_expires_at, updated_at)
        VALUES (:key, 1, :utc, :expires, :utc)
        ON CONFLICT (bucket_key) DO UPDATE SET
            attempt_count = rate_limits.attempt_count + 1, updated_at = :utc
        WHERE rate_limits.attempt_count < :cap
        RETURNING attempt_count
    """), dict(key=key, utc=utc, expires=utc+timedelta(days=3), cap=DAILY_LIMIT)).scalar()
    db.commit()
    return used


def choose_action(client, signals, actions):
    if not set(actions).issubset(ACTIONS) or any(
        flag not in {f"{k}_{v}" for k in ("sales", "transactions", "ticket", "receipts")
                     for v in ("up", "down", "flat")} for flag in signals
    ):
        raise ValueError("Unsupported indicator")
    # No user prompt, context, database fields, names, amounts or business identifiers.
    config = types.GenerateContentConfig(
        system_instruction=("Choose one business action. Prioritize urgent cash collection, "
                            "then realistic conversion opportunities. Output exactly one allowed action key."),
        temperature=0, max_output_tokens=128,
        http_options=types.HttpOptions(timeout=6000, retry_options=types.HttpRetryOptions(attempts=1)),
    )
    response = client.models.generate_content(
        model=resolve_gemini_model_candidates()[0],
        contents="Trends: " + ", ".join(signals) + "\nAllowed actions: " + ", ".join(actions), config=config)
    answer = (response.text or "").strip()
    if answer not in actions:
        raise ValueError("Unrecognized action")
    return answer


def add_advice(db, tenant, now, review, es):
    metrics = review.figures
    actions = choices(metrics)
    review.ai_status = "local"
    if not actions:
        review.advice = ("Aún no hay actividad suficiente para priorizar una acción." if es else
                         "There is not enough recorded activity to prioritize an action yet.")
        return
    selected = actions[0]
    if len(actions) > 1:
        try:
            client = get_gemini_client()
            if client is None:
                raise RuntimeError("No provider configured")
            used = reserve(db, tenant, now)
            review.remaining = DAILY_LIMIT - used if used else 0
            if used is None:
                review.ai_status = "limit"
            else:
                selected = choose_action(client, indicators(metrics), actions)
                review.engine = "gemini"
                review.ai_status = "selected"
        except Exception as error:
            db.rollback()
            logger.warning("Commercial advice unavailable (%s)", type(error).__name__)
            review.ai_status = "unavailable"
    evidence = {
        "collect_overdue": money(metrics["overdue_cents"]),
        "close_accepted": str(metrics["accepted_without_sale"]),
        "review_quotes": str(metrics["open_quotes"]),
        "recover_volume": f"{metrics['sales_count']} vs. {metrics['sales_prior_count']}",
        "compare_items": money(metrics["ticket_cents"] or 0),
        "check_balances": money(metrics["balance_cents"] - metrics["overdue_cents"]),
        "review_mix": money(metrics["sales_cents"]),
    }
    review.advice = ACTIONS[selected][0 if es else 1] + " (" + evidence[selected] + ")"


def still_authorized(db, request, uid, tenant):
    # The role, company, enabled modules or login may change while the provider is responding.
    db.expire_all()
    user = db.query(UserModel).join(SessionModel, SessionModel.user_id == UserModel.id).filter(
        UserModel.id == uid, UserModel.tenant_id == tenant,
        SessionModel.token == hash_token(request.cookies.get("session_token", "")),
        SessionModel.expires_at > datetime.now(timezone.utc).replace(tzinfo=None)).first()
    return user is not None and business_insights_enabled(user, get_enabled_module_codes(db, tenant))
