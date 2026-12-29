"""Meta verification shared by the isolated pilot and the Inbox receiver."""
import hashlib
import hmac
import json

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse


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
