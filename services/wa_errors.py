"""WhatsApp diagnostics. Never log provider bodies, addresses, auth headers or media IDs."""
import logging

logger = logging.getLogger("nura.whatsapp")


def code(error):
    value = error.get("code") if isinstance(error, dict) else None
    return value if type(value) is int and 0 < value <= 2147483647 else None


def rejected(response, stage):
    try:
        data = response.json()
        number = code(data.get("error")) if isinstance(data, dict) else None
    except (ValueError, TypeError, RecursionError):
        number = None
    logger.warning("WhatsApp rejection stage=%s http=%d meta_code=%s", stage, response.status_code, number)
    return number


def receipt_code(status):
    errors = status.get("errors")
    number = code(errors[0]) if isinstance(errors, list) and errors else None
    logger.warning("WhatsApp rejection stage=receipt meta_code=%s", number)
    return number


def diagnostic(state, number):
    return {"meta_error_code": number} if state == "failed" and number else {}
