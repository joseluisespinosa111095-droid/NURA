"""Private media for the existing single-operator pilot only."""
import base64
import hashlib
import hmac
import json
import re
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from fastapi import HTTPException
from sqlalchemy.orm import Session

from models import (WhatsAppMedia as Media, WhatsAppInboxEvent as Event, UserModel,
                    CommerceQuoteModel as Quote, TenantModel)
from services import wa_errors, wa_files as files, wa_replies as wa, wa_pending
from services.commerce import get_commerce_quote
from services.sales_pdf import quote_pdf
from services.modules import is_module_enabled
from services.wa_webhook import inbox_routes

LABELS = {"audio": "Audio", "image": "Foto", "video": "Video", "document": "Documento"}


def config(user):
    cfg = wa.configuration(user)
    if not cfg or not cfg.get("pilot"):
        raise HTTPException(403)
    return cfg


def incoming(msg):
    kind = msg.get("type")
    if not isinstance(kind, str) or kind not in LABELS:
        return
    obj = msg.get(kind)
    if not isinstance(obj, dict) or not re.fullmatch(r"\d{1,32}", str(obj.get("id", "")), re.ASCII):
        return
    mime = str(obj.get("mime_type", "")).split(";")[0].lower().strip()
    if mime not in files.TYPES or files.TYPES[mime][0] != kind:
        return
    name = files.filename(str(obj.get("filename") or LABELS[kind]), files.TYPES[mime][1])
    caption = obj.get("caption", "")
    if not isinstance(caption, str) or len(caption) > 1024:
        return
    digest = obj.get("sha256")
    if digest is not None and (not isinstance(digest, str) or not 1 <= len(digest) <= 64):
        return
    return dict(remote_id=str(obj["id"]), digest=digest, kind=kind, mime=mime, filename=name), caption.strip()


def add(db, event, origin, **fields):
    item = Media(id=str(uuid4()), tenant_id=event.tenant_id, binding=event.binding,
                 event_id=event.id, origin=origin, **fields)
    db.add(item)
    return item.id


def reserve(db, event, key, media):
    if media:
        add(db, event, key, kind=media.kind, filename=media.name, mime=media.mime, content=media.data)


def lookup(db, user, origins):
    cfg = wa.configuration(user)
    if not cfg or not cfg.get("pilot") or not origins:
        return {}
    rows = db.query(Media.origin, Media.id, Media.filename, Media.kind, Media.mime).join(
        Event, Event.id == Media.event_id).filter(
        Media.tenant_id == user.tenant_id, Media.binding == cfg["binding"],
        Event.tenant_id == user.tenant_id, Event.binding == cfg["binding"],
        Event.phone.in_(cfg["allowed"]), Media.origin.in_(origins))
    return {m.origin: dict(media=dict(id=m.id, name=m.filename, kind=m.kind, mime=m.mime)) for m in rows}


def private(db, user, key):
    cfg = config(user)
    row = db.query(Media).join(Event, Event.id == Media.event_id).filter(
        Media.id == key, Media.tenant_id == user.tenant_id, Media.binding == cfg["binding"],
        Event.tenant_id == user.tenant_id, Event.binding == cfg["binding"],
        Event.phone.in_(cfg["allowed"])).first()
    if not row:
        raise HTTPException(404)
    return cfg, row


def download(cfg, remote_id, digest, name, kind):
    headers = {"Authorization": "Bearer " + cfg["token"]}
    try:
        path = f"https://graph.facebook.com/{cfg['version']}/{remote_id}"
        res = requests.get(path, params={"phone_number_id":cfg["phone_id"]}, headers=headers,
                           timeout=(3, 8), allow_redirects=False)
        if res.status_code != 200:
            raise ValueError()
        info = res.json()
        url = info["url"]
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc not in ("lookaside.fbsbx.com", "lookaside.facebook.com")
                or str(info["id"]) != remote_id or int(info.get("file_size", 0)) > files.LIMIT):
            raise ValueError()
        with requests.get(url, headers=headers, stream=True, timeout=(3, 12), allow_redirects=False) as data:
            if data.status_code != 200:
                raise ValueError()
            buf = bytearray()
            for chunk in data.iter_content(65536):
                if len(buf) + len(chunk) > files.LIMIT:
                    raise HTTPException(413)
                buf.extend(chunk)
        checksum = hashlib.sha256(buf)
        if not (digest or info.get("sha256")):
            raise ValueError()
        for value in (digest, info.get("sha256")):
            if value and value not in (checksum.hexdigest(), base64.b64encode(checksum.digest()).decode()):
                raise ValueError()
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(502, "Media unavailable") from None
    return files.normalize(name, bytes(buf), expected=kind)


def materialize(db, user, key):
    cfg, row = private(db, user, key)
    if row.content is None:
        args = row.remote_id, row.digest, row.filename, row.kind
        db.rollback()
        file = download(cfg, *args)
        _, row = private(db, user, key)
        if row.content is None:
            row.content, row.filename, row.mime = file.data, file.name, file.mime
            row.remote_id, row.digest = None, None
            db.commit()
    return row


def cache_incoming(engine, tenant, key):
    # Fresh session after the signed webhook commits. Authorized open retries a missed download.
    _, pilot = inbox_routes().get(tenant, (None, None))
    if not pilot or not pilot.operator:
        return
    with Session(engine) as db:
        actor = db.query(UserModel).join(TenantModel, TenantModel.id == UserModel.tenant_id).filter(
            UserModel.tenant_id == tenant, UserModel.email == pilot.operator, TenantModel.is_active.is_(True)).first()
        if actor and is_module_enabled(db, tenant, "CORE"):
            try:
                materialize(db, actor, key)
            except HTTPException:
                pass


def upload(cfg, file):
    url = f"https://graph.facebook.com/{cfg['version']}/{cfg['phone_id']}/media"
    try:
        res = requests.post(url, headers={"Authorization":"Bearer " + cfg["token"]},
            data={"messaging_product":"whatsapp", "type":file.mime},
            files={"file":(file.name, file.data, file.mime)}, timeout=(4, 20), allow_redirects=False)
        if 400 <= res.status_code < 500:
            code = wa_errors.rejected(res, "upload")
            raise HTTPException(502, detail=wa_errors.diagnostic("failed", code))
        if res.status_code in (200, 201):
            key = res.json()["id"]
            if isinstance(key, str) and re.fullmatch(r"[0-9]{1,32}", key):
                body = {"id":key}
                if file.kind == "document":
                    body["filename"] = file.name
                if file.voice:
                    body["voice"] = True
                return {"type":file.kind, file.kind:body}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    raise HTTPException(502, "Upload failed")


def quotes(db, thread):
    query = db.query(Quote).filter_by(tenant_id=thread.tenant_id)
    return query.filter_by(customer_id=thread.customer_id) if thread.customer_id else query.filter_by(
        lead_id=thread.lead_id, customer_id=None)


def quote_data(db, user, thread, key):
    if not is_module_enabled(db, user.tenant_id, "COMMERCE"):
        raise HTTPException(403)
    if not quotes(db, thread).filter_by(id=key).first():
        raise HTTPException(404)
    q = get_commerce_quote(db, user.tenant_id, key)
    tenant = user.tenant
    inputs = [q, tenant.name, tenant.legal_name, tenant.logo_data_url, tenant.business_phone, tenant.business_address]
    version = hashlib.sha256(json.dumps(inputs, sort_keys=True, default=str).encode()).hexdigest()
    return q, version


def pdf(user, q):
    return files.File("document", files.filename(q["quote_number"], "pdf"), "application/pdf",
                      quote_pdf(user.tenant, q))


def checked(db, user, target, data, *, lock=False):
    cfg = config(user)
    if not user.tenant.is_active or not is_module_enabled(db, user.tenant_id, "CORE"):
        raise HTTPException(403)
    if not data.confirm:
        raise HTTPException(403)
    if hasattr(data, "history"):
        event = db.query(Event).filter_by(id=target, tenant_id=user.tenant_id,
                                         binding=cfg["binding"], message_key=None).first()
        if not event:
            raise HTTPException(404)
        events, sent = wa_pending.history(db, event, lock=lock)
        if data.history.model_dump() != wa_pending.snapshot(events, sent) or wa_pending.reason(db,cfg,events,sent):
            raise HTTPException(409)
        return cfg, None, wa_pending.source_event(events)
    cfg, thread, event = wa.snapshot(db, user, target, data.reply_to, data.last_id, lock=lock)
    if wa.reason(db, thread, cfg, event, data.reply_to, chat=True):
        raise HTTPException(409)
    return cfg, thread, event


def send(db, user, target, data, raw=None):
    cfg, thread, event = checked(db, user, target, data)
    quote_id = getattr(data, "quote_id", None)
    if quote_id:
        q, tag = quote_data(db, user, thread, quote_id)
        if not hmac.compare_digest(tag, data.version):
            raise HTTPException(409)
        file = pdf(user, q)
        files.size(file.data)
    # No open transaction while converting or uploading. Upload alone has no recipient.
    db.rollback()
    if not quote_id:
        file = files.normalize(data.name, raw, data.voice)
    payload = upload(cfg, file)
    db.expire_all()
    current, thread, event = checked(db, user, target, data, lock=True)
    if current != cfg or (quote_id and quote_data(db, user, thread, quote_id)[1] != tag):
        raise HTTPException(409)
    label = "Nota de voz" if file.voice else LABELS[file.kind]
    if thread is None:
        return wa_pending.send(db, user, event, data, media=file, content=payload, label=label)
    return wa.reserve_and_submit(db, user, thread, event, cfg, label, payload,
                                 after_message_id=data.last_id, media=file)
