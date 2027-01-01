"""Shared policy for new audit metadata and immutable historical entries."""
import json
import re

SENSITIVE_AUDIT_KEYS = {
    "config_json", "curp", "password", "new_password", "password_hash", "token", "reset_token",
    "token_hash", "session_token", "csrf_token", "secret", "bootstrap_secret",
    "rate_limit_hmac_secret", "api_key", "email", "raw_email",
    "phone", "phone_primary", "phone_secondary", "address_full",
    "tax_id_rfc", "date_of_birth", "full_legal_name", "full_name",
    "first_name", "middle_name", "last_name",
    "content", "summary_notes", "reason_or_note", "approval_notes", "disbursement_notes"
}


# Only operational identifiers, categories, counters and amounts. Never stringify
# arbitrary structures or accept free-form reasons, references, URLs or notes.
FIELDS = frozenset("""
activity_type actual amount_cents archived assigned_role balance_cents case_number cause
code commission_number contact_id contact_type count counted_cents crm_timezone currency
customer_id customer_number day days_past_due default_commission_bps deposit_cents
difference_cents early_payoff_rebate_cents enabled_modules entity_type event
expected_commission_cents expires_in_minutes from_language from_stage funded_amount_cents
has_business_address has_business_phone has_logo has_whatsapp_url interaction_id
interaction_type is_active is_superadmin item_type lead_number lender_code lender_id
lender_type lines_count linked_existing loan_number logo_bytes media_id method module_code
months msg_len offered_amount_cents opportunity_id other_sessions_revoked outcome
overdue_amount_cents owner_user_id paid_commission_cents previous_close_id
previous_counted_cents previous_currency previous_price previous_status price
principal_cents product_type promised_cents quote quote_id quote_number
rebated_installments_count remaining_total_cents requested_amount_cents required
rescheduled_at retry_after_sec revision role sale scheduled_at scope sessions_revoked
slug source stage status submission_id target_user_id tenant_id tenant_slug to_language
to_stage total_amount total_cents type unit_id unit_price unpaid_principal_cents
updated_fields user_id version visibility zone reason_provided intelligence_mode whatsapp_mode trial_start trial_end
""".split())
CODE = re.compile(r"[A-Za-z0-9_.,:/+\-]+")
MODULE = re.compile(r"[A-Z][A-Z0-9_]{0,49}")
CALENDAR_VALUES = {
    "assigned_user_id": re.compile(r"[1-9][0-9]{0,18}"),
    "previous_assigned_user_id": re.compile(r"[1-9][0-9]{0,18}"),
    "previous_interaction_id": re.compile(r"[1-9][0-9]{0,18}"),
    "duration_minutes": re.compile(r"15|30|45|60|75|90|105|120"),
    "provider_count": re.compile(r"[1-9][0-9]{0,9}"),
    "review_count": re.compile(r"0|[1-9][0-9]{0,9}"),
}


def _object(raw):
    if not isinstance(raw, str) or len(raw) > 65536:
        return {}
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _module_snapshot(raw, include_lender):
    data = _object(raw)
    modules = data.get("enabled_modules")
    if not isinstance(modules, list) or not all(isinstance(m, str) and MODULE.fullmatch(m) for m in modules):
        return None
    result = {"enabled_modules": modules}
    # Preserve the legal entity in the immutable platform change record only.
    if include_lender:
        name = data.get("lending_entity_name")
        result["lending_entity_name"] = name if isinstance(name, str) and len(name) <= 200 else None
    zone = data.get("crm_timezone")
    if isinstance(zone, str) and CODE.fullmatch(zone):
        result["crm_timezone"] = zone
    return json.dumps(result, sort_keys=True)


def audit_details(details, limit=255, *, include_lender=False):
    result = {}
    for key, value in details.items():
        if str(key).lower() in SENSITIVE_AUDIT_KEYS:
            continue
        if key in CALENDAR_VALUES:
            # Both the original integer and its audited string must round-trip.
            if type(value) in (int, str) and len(str(value)) <= limit and CALENDAR_VALUES[key].fullmatch(str(value)):
                result[key] = str(value)
        elif key in ("before", "after"):
            snapshot = _module_snapshot(value, include_lender)
            if snapshot and len(snapshot) <= limit:
                result[key] = snapshot
        # Activation metrics distinguish property visits and installment bookings.
        # Keep generated numeric identifiers, never a free-form bank reference.
        elif key == "estate_id" and re.fullmatch(r"[1-9][0-9]{0,18}", str(value)):
            if len(str(value)) <= limit:
                result[key] = str(value)
        elif key == "reference" and isinstance(value, str):
            if len(value) <= limit and re.fullmatch(r"VTA-[0-9]{6,19}/[1-9][0-9]{0,2}", value):
                result[key] = value
        elif key == "path" and isinstance(value, str):
            if re.fullmatch(r"/api/(?:[a-z][a-z0-9_-]*|[0-9]+)(?:/(?:[a-z][a-z0-9_-]*|[0-9]+))*", value):
                result[key] = value[:limit]
        elif key == "reason" and isinstance(value, str) and value:
            result["reason_provided"] = "True"
        elif key == "correction_reason" and value in ("conteo", "captura", "fondo"):
            result[key] = value
        elif key == "fields" and isinstance(value, list):
            if all(isinstance(v, str) and re.fullmatch("[a-z_]+", v) for v in value):
                result["updated_fields"] = ",".join(value)[:limit]
        elif key in FIELDS and isinstance(value, (str, int, float, bool)):
            text = str(value)
            if CODE.fullmatch(text) and "://" not in text:
                result[key] = text[:limit]
    return result


def read_audit_details(raw):
    return audit_details(_object(raw), 2048) or None
