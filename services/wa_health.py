"""Read-only pilot diagnostics. No message, token or phone number in snapshots."""
import asyncio
import logging
import os
from collections import deque
from datetime import timedelta

import requests

from db_config import SessionLocal
from models import (InboxMessage, TenantModel, UserModel, WhatsAppInboxReply as Reply,
                    WhatsAppPendingReply as Pending)
from services import wa_errors, wa_replies, wa_webhook
from services.modules import is_module_enabled

log = logging.getLogger("nura.whatsapp")
INTERVAL = 900
_STARTED = wa_replies.now()
# The restricted pilot permits exactly one binding. Replace snapshots atomically.
_history = deque(maxlen=192)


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
                return messaging_status(res.json(), cfg)
            if res.status_code < 500:
                status = "denied" if res.status_code in (400, 401, 403) else "unavailable"
                return status, wa_errors.rejected(res, "check"), []
        except requests.Timeout:
            pass
        except (requests.RequestException, ValueError, RecursionError):
            break
    return "unavailable", None, []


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
        status, code, issues = probe(cfg) if cfg else ("configuration", None, [])
        key = (tenant, wa_webhook.scope_key(pair))
        _history.appendleft((key, dict(at=wa_replies.now(), status=status, code=code, issues=issues)))
        log.info("WhatsApp check status=%s meta_code=%s issues=%s", status, code, issues)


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


def report(db, user):
    tenant = user.tenant_id
    pair, pilot = wa_webhook.inbox_routes().get(tenant, (None, None))
    if not pilot or not pilot.operator or pilot.operator != user.email or not user.is_active or user.role != "OWNER_ADMIN":
        return None
    if os.getenv("WA_INBOX_SEND") != "true":
        return dict(status="off", attempts=[], checks=[])
    key = (tenant, wa_webhook.scope_key(pair))
    checks = [v for k, v in list(_history) if k == key]
    attempts = recent(db, *key)
    now = wa_replies.now()
    last = attempts[0] if attempts else None
    latest = checks[0] if checks else None
    status = "attention"
    current = latest and timedelta(0) <= now - latest["at"] <= timedelta(minutes=17)
    delivered = (last and last["state"] in ("delivered", "read") and _STARTED <= last["at"] <= now
                 and now - last["at"] < timedelta(hours=24))
    if not wa_replies.configuration(user):
        status = "configuration"
    elif current and latest["status"] in ("blocked", "limited"):
        # An alert can be specific to business-initiated messages. Never disable replies here.
        status = "delivered_with_alerts" if delivered else latest["status"]
    elif last and last["state"] == "failed":
        status = "failed"
    elif current:
        if latest["status"] != "reachable":
            status = latest["status"]
        elif delivered:
            status = "operational"
    return dict(status=status, attempts=attempts, checks=checks[:1] + [
        item for item in checks[1:] if item["status"] != "reachable"][:5])
