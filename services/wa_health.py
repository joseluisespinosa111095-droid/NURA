"""Read-only pilot diagnostics. No message, token or phone number in snapshots."""
import asyncio
import logging
import os
from datetime import timedelta

import requests
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from db_config import SessionLocal
from models import (InboxMessage, TenantModel, UserModel, WhatsAppInboxReply as Reply,
                    WhatsAppPendingReply as Pending, WhatsAppHealthCheck as Check)
from services import wa_errors, wa_replies, wa_webhook
from services.modules import is_module_enabled

log = logging.getLogger("nura.whatsapp")
INTERVAL = 900
_STARTED = wa_replies.now()
SLOTS = 48 * 3600 // INTERVAL


def read_access(cfg, path, params):
    try:
        res = requests.get(f"https://graph.facebook.com/{cfg['version']}/{path}", params=params,
                           headers={"Authorization": "Bearer " + cfg["token"]},
                           timeout=(3, 5), allow_redirects=False)
        if res.status_code == 200:
            body = res.json()
            if isinstance(body, dict) and "error" not in body:
                return body
    except (requests.RequestException, ValueError, RecursionError):
        pass
    return {}


def permission_state(body):
    """Use only the two scope names. Never follow provider pagination links."""
    if not isinstance(body, dict) or not isinstance(body.get("data"), list) or "error" in body:
        return "unknown"
    scopes = ("whatsapp_business_messaging", "whatsapp_business_management")
    found = {}
    for row in body["data"]:
        if not isinstance(row, dict) or not isinstance(row.get("permission"), str):
            return "unknown"
        name = row["permission"]
        if name in scopes:
            if name in found or row.get("status") not in ("granted", "declined", "expired"):
                return "unknown"
            found[name] = row["status"]
    paging = body.get("paging", {})
    if len(found) < 2 and (not isinstance(paging, dict) or paging.get("next") or paging.get("previous")):
        return "unknown"
    missing = tuple(found.get(name) != "granted" for name in scopes)
    return {(False, False): "granted", (True, False): "missing_messaging",
            (False, True): "missing_management", (True, True): "missing_both"}[missing]


def check_access(cfg, health):
    # Both scopes can be granted even when the system user can only view templates.
    me = read_access(cfg, "me", {"fields": "id,permissions"})
    scopes = permission_state(me.get("permissions"))
    actor = me.get("id")
    businesses = [x.get("id") for x in wa_webhook.objects(health, "entities")
                  if x.get("entity_type") == "BUSINESS"]
    if (scopes != "granted" or not actor or len(businesses) != 1 or
            not isinstance(businesses[0], str) or not businesses[0].isascii() or not businesses[0].isdigit()):
        return scopes, "unknown"
    acl = read_access(cfg, cfg["waba_id"] + "/assigned_users",
                      {"business": businesses[0], "fields": "id,tasks"})
    matches = [x.get("tasks") for x in wa_webhook.objects(acl, "data") if x.get("id") == actor]
    if len(matches) != 1 or not isinstance(matches[0], list):
        # Do not infer removal from an incomplete page or a different ID namespace.
        return scopes, "unknown"
    tasks = matches[0]
    if "MANAGE" in tasks:
        return scopes, "managed"
    if tasks == ["VIEW_TEMPLATES"]:
        return scopes, "templates_only"
    return scopes, "changed"


def save_check(db, tenant, binding, at, status, code, issues, permissions, access):
    # One UTC quarter-hour per tenant and line. An older worker cannot overwrite a newer check.
    slot = int(at.timestamp()) // INTERVAL
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    values = dict(checked_at=at, status=status, code=code, issues=issues, permissions=permissions, access=access)
    stmt = insert(Check).values(tenant_id=tenant, binding=binding, slot=slot, **values)
    db.execute(stmt.on_conflict_do_update(index_elements=["tenant_id", "binding", "slot"],
                                          set_=values, where=Check.checked_at < at))
    db.query(Check).filter(Check.tenant_id == tenant, Check.slot <= slot - SLOTS).delete(
        synchronize_session=False)
    db.commit()


def messaging_status(data, cfg):
    """Reduce Meta's health report to bounded, non-identifying status fields."""
    if not isinstance(data, dict) or data.get("id") != cfg["phone_id"]:
        return "mismatch", None, []
    health = data.get("health_status")
    if not isinstance(health, dict):
        return "unavailable", None, []
    states = {"AVAILABLE": "reachable", "LIMITED": "limited", "BLOCKED": "blocked"}
    overall = health.get("can_send_message")
    required = {"PHONE_NUMBER": cfg["phone_id"], "WABA": cfg["waba_id"]}
    seen, issues = set(), []
    for node in wa_webhook.objects(health, "entities"):
        kind, state = node.get("entity_type"), node.get("can_send_message")
        if kind not in ("PHONE_NUMBER", "WABA", "BUSINESS", "APP"):
            continue
        if kind in required and node.get("id") != required[kind]:
            return "mismatch", None, []
        if kind in seen or not isinstance(state, str) or state not in states:
            return "unavailable", None, []
        seen.add(kind)
        if state == "AVAILABLE":
            continue  # Available nodes can have unrelated calling warnings.
        if state == "BLOCKED" or overall == "AVAILABLE":
            overall = state
        codes = []
        for error in wa_webhook.objects(node, "errors"):
            value = error.get("error_code")
            if type(value) is int and 0 < value <= 9999999 and value not in codes:
                codes.append(value)
                if len(codes) == 4:
                    break
        issues.append(dict(entity=kind, status=states[state], codes=codes))
    if not required.keys() <= seen or not isinstance(overall, str) or overall not in states:
        return "unavailable", None, []
    return states[overall], None, issues


def probe(cfg):
    url = f"https://graph.facebook.com/{cfg['version']}/{cfg['phone_id']}"
    for attempt in range(2):
        try:
            res = requests.get(url, params={"fields": "id,health_status"},
                               headers={"Authorization": "Bearer " + cfg["token"]},
                               timeout=(3, 5), allow_redirects=False)
            if res.status_code == 200:
                data = res.json()
                result = messaging_status(data, cfg)
                access = check_access(cfg, data["health_status"]) if result[0] in (
                    "reachable", "limited", "blocked") else ("unknown", "unknown")
                return (*result, *access)
            if res.status_code < 500:
                status = "denied" if res.status_code in (400, 401, 403) else "unavailable"
                code = wa_errors.rejected(res, "check")
                scopes = "unknown" if code == 190 or status != "denied" else check_access(cfg, {})[0]
                return status, code, [], scopes, "unknown"
        except requests.Timeout:
            pass
        except (requests.RequestException, ValueError, RecursionError):
            break
    return "unavailable", None, [], "unknown", "unknown"


def check():
    for tenant, (pair, pilot) in wa_webhook.inbox_routes().items():
        if not pilot or not pilot.operator or os.getenv("WA_INBOX_SEND") != "true":
            continue
        with SessionLocal() as db:
            business = db.get(TenantModel, tenant)
            if not business or not business.is_active or not is_module_enabled(db, tenant, "CORE"):
                continue
            user = db.query(UserModel).filter_by(tenant_id=tenant, email=pilot.operator).one_or_none()
            cfg = wa_replies.configuration(user) if user else None
        result = probe(cfg) if cfg else ("configuration", None, [], "unknown", "unknown")
        with SessionLocal() as db:
            save_check(db, tenant, wa_webhook.scope_key(pair), wa_replies.now(), *result)
        log.info("WhatsApp check status=%s meta_code=%s issues=%s permissions=%s access=%s", *result)


async def monitor():
    while True:
        try:
            await asyncio.to_thread(check)
        except Exception:
            # A monitoring failure must not stop the API or disclose exception details.
            log.warning("WhatsApp check unavailable")
        await asyncio.sleep(INTERVAL)


def recent(db, tenant, binding):
    # Query only status metadata, never load the message text or its recipient.
    rows = []
    for model, stamp in ((Reply, InboxMessage.created), (Pending, Pending.created)):
        q = db.query(stamp, model.state, model.meta_error_code).select_from(model)
        if model is Reply:
            q = q.join(InboxMessage, (InboxMessage.tenant_id == Reply.tenant_id) &
                       (InboxMessage.request_key == Reply.outgoing_key))
        rows.extend(q.filter(model.tenant_id == tenant, model.binding == binding)
                    .order_by(stamp.desc(), model.id.desc()).limit(10).all())
    return sorted([dict(at=wa_replies.utc(at), state=state, code=code if state == "failed" else None)
                   for at, state, code in rows], key=lambda x: x["at"], reverse=True)[:10]


def severity(row):
    if row.permissions in ("missing_messaging", "missing_both") or row.access == "templates_only":
        return "critical"
    if row.status in ("denied", "mismatch", "configuration"):
        return "critical"
    if any(i["entity"] in ("APP", "PHONE_NUMBER") and i["status"] == "blocked" for i in row.issues):
        return "critical"
    if row.status == "unavailable":
        return "unknown"
    if row.status != "reachable" or row.permissions != "granted" or row.access != "managed":
        return "warning"
    return "clear"


def history(db, tenant, binding, now):
    slot = int(now.timestamp()) // INTERVAL
    rows = db.query(Check).filter_by(tenant_id=tenant, binding=binding).filter(
        Check.slot > slot - SLOTS, Check.slot <= slot).order_by(Check.slot.desc()).all()
    timeline = ["gap"] * SLOTS
    checks = []
    previous = None
    for row in rows:
        timeline[row.slot - slot + SLOTS - 1] = severity(row)
        fingerprint = (row.status, row.code, row.issues, row.permissions, row.access)
        if fingerprint != previous and len(checks) < 8:
            checks.append(dict(at=wa_replies.utc(row.checked_at), status=row.status, code=row.code,
                               issues=row.issues, permissions=row.permissions, access=row.access))
        previous = fingerprint
    return checks, timeline


def monitor_status(latest, last, now):
    if not latest:
        return "attention" if now - _STARTED < timedelta(minutes=17) else "stale"
    if not timedelta(0) <= now - latest["at"] <= timedelta(minutes=17):
        return "stale"
    if latest["code"] == 190:
        return "credential"
    if latest["permissions"].startswith("missing_"):
        return latest["permissions"]
    if latest["access"] in ("templates_only", "changed"):
        return latest["access"]
    if latest["status"] in ("denied", "mismatch", "configuration", "unavailable"):
        return latest["status"]
    if any(i["entity"] in ("APP", "PHONE_NUMBER") and i["status"] == "blocked" for i in latest["issues"]):
        return "line_blocked"
    recent_attempt = last and timedelta(0) <= now - last["at"] < timedelta(hours=24)
    if recent_attempt and last["state"] == "failed":
        return "failed"
    if latest["permissions"] != "granted":
        return "unverified"
    if latest["access"] == "unknown":
        return "access_unknown"
    delivered = recent_attempt and last["state"] in ("delivered", "read")
    if latest["status"] in ("blocked", "limited"):
        return "delivered_with_alerts" if delivered else latest["status"]
    if delivered and last["at"] >= _STARTED:
        return "operational"
    return "attention"


def report(db, user):
    tenant = user.tenant_id
    pair, pilot = wa_webhook.inbox_routes().get(tenant, (None, None))
    if not pilot or not pilot.operator or pilot.operator != user.email or not user.is_active or user.role != "OWNER_ADMIN":
        return None
    if os.getenv("WA_INBOX_SEND") != "true":
        return dict(status="off", attempts=[], checks=[])
    key = (tenant, wa_webhook.scope_key(pair))
    now = wa_replies.now()
    checks, timeline = history(db, *key, now)
    attempts = recent(db, *key)
    status = monitor_status(checks[0] if checks else None, attempts[0] if attempts else None, now)
    if not wa_replies.configuration(user):
        status = "configuration"
    return dict(status=status, attempts=attempts, checks=checks, timeline=timeline)
