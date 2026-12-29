"""Meta verification shared by the isolated pilot and the Inbox receiver."""
import hashlib
import hmac
import json
import os
import re

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse

from db_config import is_production


def handshake(request: Request, verify_token: str):
    q = request.query_params
    # Meta includes the verification token in the URL. Omit it from server access logs.
    request.scope["query_string"] = b""
    challenge = q.get("hub.challenge","")
    if (not verify_token or q.get("hub.mode") != "subscribe" or not challenge or len(challenge)>512
            or not hmac.compare_digest(q.get("hub.verify_token","").encode(),
                                       verify_token.encode())):
        raise HTTPException(403)
    return PlainTextResponse(challenge, headers={"Cache-Control":"no-store"})


async def signed_body(request: Request, secret: str):
    if not secret:
        raise HTTPException(404)
    raw = bytearray()
    async for part in request.stream():
        if len(raw)+len(part)>1048576:
            raise HTTPException(413)
        raw.extend(part)
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(("sha256="+signature).encode(),
                               request.headers.get("x-hub-signature-256","").encode()):
        raise HTTPException(403)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400)
    if not isinstance(data,dict) or data.get("object") != "whatsapp_business_account":
        raise HTTPException(400)
    return data


def objects(d,key):
    values = d.get(key)
    return (v for v in values if isinstance(v,dict)) if isinstance(values,list) else ()


def valid_id(value):
    return isinstance(value,str) and 0 < len(value) <= 512 and value.isascii() and value.isprintable() and bool(value.strip())


def inbox_routes():
    """Map each business to ((account, phone ID), permitted test origin or None)."""
    secret = os.getenv("WA_INBOX_APP_SECRET", "")
    token = os.getenv("WA_INBOX_VERIFY_TOKEN", "")
    if (os.getenv("WA_INBOX_ENABLED") != "true" or min(len(secret.strip()), len(token.strip())) < 24
            or secret == token):
        return {}
    result, numbers = {}, set()
    try:
        rows = json.loads(os.environ["WA_INBOX_BINDINGS"])
        if not isinstance(rows, list):
            return {}
        if os.getenv("WA_PILOT_ENABLED") == "true":
            test = json.loads(os.environ["WA_PILOT_BINDINGS"])
            if not isinstance(test, list):
                return {}
            numbers.update(row["phone_id"] for row in test)
        for row in rows:
            tid, phone, account = row["tenant_id"], row["phone_id"], row["waba_id"]
            keys = {"tenant_id", "phone_id", "waba_id"}
            test_from = None
            if is_production() or "test_from" in row:
                # Extra key also prevents an older release from accepting this as unrestricted.
                keys.add("test_from")
                test_from = row["test_from"]
                if (len(rows) != 1 or not isinstance(test_from, str)
                        or not re.fullmatch(r"[1-9][0-9]{6,14}", test_from)
                        or any(os.getenv(flag, "false") != "false" for flag in
                               ("WA_INBOX_SEND", "WA_INBOX_REMINDERS", "WA_PILOT_ENABLED", "WA_PILOT_SEND"))):
                    return {}
            if (set(row) != keys or
                    type(tid) is not int or not 0 < tid <= 2147483647 or tid in result or
                    not all(re.fullmatch(r"[0-9]{5,24}", n) for n in (phone, account)) or phone in numbers):
                return {}
            numbers.add(phone)
            result[tid] = ((account, phone), test_from)
    except (KeyError, ValueError, TypeError, RecursionError):
        return {}
    return result


def bindings():
    return {tid: pair for tid, (pair, _) in inbox_routes().items()}


def scope_key(pair):
    return hashlib.sha256(":".join(pair).encode()).hexdigest()
