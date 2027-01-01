"""Owner-only bulk catalog changes, recomputed atomically on confirmation."""
import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import CatalogConnection, CommerceItemModel as Item, TenantModel
from services.audit import record_audit_event
from services.catalog_sheet import LABELS, LIMIT, mapping, matrix, normalize, workbook

router = APIRouter(prefix="/api/commerce/catalog", dependencies=[Depends(require_module("COMMERCE"))])
owner = require_roles("OWNER_ADMIN")
write = [Depends(verify_csrf)]


@router.get("/availability")
def availability(response: Response, item_id: list[int] = Query(..., min_length=1, max_length=100),
                 user=Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")),
                 db: Session = Depends(get_db)):
    """Refresh a draft in one read. Unavailable identifiers are omitted for every tenant."""
    if any(key < 1 or key > 2147483647 for key in item_id):
        raise HTTPException(422, "Identificador de artículo inválido.")
    rows = db.query(Item.id, Item.name, Item.sku, Item.barcode, Item.item_type, Item.stock_snapshot).filter(
        Item.tenant_id == user.tenant_id, Item.is_active.is_(True), Item.id.in_(set(item_id))).all()
    response.headers["Cache-Control"] = "private, no-store"
    return dict(checked_at=datetime.now(timezone.utc), items=[
        dict(id=r.id, name=r.name, code=r.sku or r.barcode, type=r.item_type,
             stock=r.stock_snapshot if r.item_type == "product" else None) for r in rows
    ])


def current_mode(db, tenant_id):
    config = db.get(CatalogConnection, tenant_id)
    return config.mode if config else "manual"


def sandbox(mode):
    sample = []
    if mode == "epos_demo":
        sample = [dict(external_id="DEMO-1", sku="00125", price="1450.00", currency="MXN",
                       stock={"Centro":0,"Norte":4})]
    return dict(mode=mode, sample=sample, live=False)


@router.get("/sandbox")
def get_mode(user=Depends(owner), db: Session=Depends(get_db)):
    return sandbox(current_mode(db,user.tenant_id))


@router.post("/sandbox", dependencies=write)
def set_mode(mode: str=Form(...), user=Depends(owner), db: Session=Depends(get_db)):
    if mode not in ("manual","file","epos_demo"):
        raise HTTPException(422,"Origen inválido.")
    db.query(TenantModel).filter_by(id=user.tenant_id).with_for_update().one()
    db.merge(CatalogConnection(tenant_id=user.tenant_id, mode=mode))
    record_audit_event(db,"CATALOG_MODE_CHANGED","catalog","SUCCESS",actor=user,
                       details={"mode":mode},commit=False)
    db.commit()
    return sandbox(mode)


@router.get("/file")
def download(kind: str="template", user=Depends(owner), db: Session=Depends(get_db)):
    if kind not in ("export","template","example"):
        raise HTTPException(422,"Archivo desconocido.")
    items = []
    if kind=="export":
        items = db.query(Item).filter_by(tenant_id=user.tenant_id,is_active=True).order_by(Item.id).all()
    if len(items)>5000:
        raise HTTPException(422,"La exportación supera los 5,000 artículos activos.")
    return Response(workbook(items,kind),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":f'attachment; filename="NURA-{kind}.xlsx"', "Cache-Control":"private, no-store"})


def plan(db, user, file, columns, confirm=None):
    tenant = user.tenant_id
    raw = file.file.read(LIMIT+1)
    try:
        rows = matrix(raw,file.filename or "")
        fields = mapping(rows[0],json.loads(columns) if columns else None)
    except (ValueError,RecursionError) as exc:
        raise HTTPException(422,str(exc)[:180]) from exc
    result = dict(header=rows[0], fields=fields, labels=LABELS, report=[], created=0,
                  updated=0, unchanged=0, errors=0, token=None)
    if not {"name","unit_price"}.issubset(fields) or not {"sku","barcode","id"}.intersection(fields):
        if confirm is not None:
            raise HTTPException(422,"Falta identificar columnas.")
        return result
    if confirm is not None:
        db.query(TenantModel).filter_by(id=tenant).with_for_update().one()
    query = db.query(Item).filter_by(tenant_id=tenant).order_by(Item.id)
    items = (query.with_for_update() if confirm is not None else query).all()
    indexes = {key:{str(getattr(it,key)):it for it in items if getattr(it,key)}
               for key in ("id","sku","barcode")}
    seen = set()
    branches = {branch.casefold():branch for it in items for branch in (it.stock_snapshot or {})}
    actions = []
    now = datetime.now(timezone.utc)
    for i, values in enumerate(rows[1:],2):
        if not any(values):
            continue
        entry = {"row":i}
        result["report"].append(entry)
        try:
            if len(values)>len(fields) and any(values[len(fields):]):
                raise ValueError("Hay datos sin encabezado.")
            data = {k:v for k,v in zip(fields,values) if k}
            keys = [(k,data[k].upper()) for k in indexes if data.get(k)]
            if not keys:
                raise ValueError("Falta SKU, código de barras o ID NURA.")
            matches = {indexes[k][v] for k,v in keys if v in indexes[k]}
            if data.get("id") and data["id"] not in indexes["id"]:
                raise ValueError("ID NURA desconocido.")
            if len(matches)>1:
                raise ValueError("Los identificadores pertenecen a artículos distintos.")
            item = next(iter(matches),None)
            if item:
                keys.append(("id",str(item.id)))
                if item.external_id or item.origin=="pos" or not item.is_active:
                    raise ValueError("Artículo externo o inactivo protegido.")
                if any(getattr(item,k) and str(getattr(item,k))!=v for k,v in keys):
                    raise ValueError("Cambio de identificador. Revisa la ficha individual.")
            if seen.intersection(keys):
                raise ValueError("Identificador repetido en el archivo.")
            seen.update(keys)
            change = normalize(data,item,now)
            for branch in (change.get("stock_snapshot") or {}):
                if branches.setdefault(branch.casefold(),branch)!=branch:
                    raise ValueError("Revisa las mayúsculas en el nombre de la sucursal.")
                if len(branches)>15:
                    raise ValueError("Máximo 15 sucursales por negocio en esta versión.")
            entry.update(name=change["name"], price=str(change["unit_price"]), code=keys[0][1])
            if "stock_snapshot" in change:
                previous = (item.stock_snapshot or {}) if item else {}
                entry["stock_changes"] = [
                    dict(branch=branch, before=previous.get(branch, {}).get("qty"), after=reading["qty"], at=reading["at"])
                    for branch, reading in change["stock_snapshot"].items() if previous.get(branch) != reading
                ]
            if item:
                change = {k:v for k,v in change.items() if getattr(item,k)!=v}
                entry.update(previous=str(item.unit_price), version=str(item.updated_at))
            status = "created" if not item else "updated" if change else "unchanged"
            entry.update(status=status, changes=list(change))
            result[status]+=1
            if change:
                actions.append((item,change))
        except ValueError as exc:
            entry.update(status="error",error=str(exc))
            result["errors"]+=1
    if actions and not result["errors"]:
        signature = json.dumps([tenant,user.id,fields,result["report"]],sort_keys=True).encode()
        result["token"]=hashlib.sha256(raw+signature).hexdigest()
    if confirm is not None:
        if result["token"]!=confirm:
            raise HTTPException(409,"Cambió la vista previa o ya se aplicó. Revisa el archivo otra vez.")
        for item,change in actions:
            if item is None:
                item=Item(tenant_id=tenant)
                db.add(item)
            for field,value in change.items():
                setattr(item,field,value)
            item.origin="file"
        try:
            db.flush()
            record_audit_event(db,"CATALOG_IMPORTED","catalog","SUCCESS",actor=user,
                details=dict(created=result["created"],updated=result["updated"],
                             unchanged=result["unchanged"],batch=confirm[:16]),commit=False)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(409,"Conflicto de códigos. Repite la vista previa.") from exc
        result["token"]=None
    return result


@router.post("/preview",dependencies=write)
def preview(file: UploadFile, columns: str=Form(""), user=Depends(owner), db: Session=Depends(get_db)):
    return plan(db,user,file,columns)


@router.post("/apply",dependencies=write)
def apply_catalog(file: UploadFile, token: str=Form(...), columns: str=Form(""),
                  user=Depends(owner), db: Session=Depends(get_db)):
    return plan(db,user,file,columns,token)
