import json
from uuid import uuid4

from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from models import UserModel, CommerceItemModel, AuditLogModel
from services.sales import local_day

BASE = "/api/commerce"
URL = BASE + "/catalog/"
ITEMS = BASE + "/items"


def test_import_roundtrip_and_scope(d1_env):
    c,h = _login("ventas@tallernorte.mx")
    other,oh = _login("ventas@clinicasur.mx")
    example = c.get(URL+"file?kind=example").content
    files = {"file":("cat.xlsx",example)}
    assert c.post(URL+"preview",files=files).status_code==403
    r=c.post(URL+"preview",headers=h,files=files)
    assert r.status_code==200,r.text
    assert r.json()["created"]==2
    data={"columns":json.dumps(r.json()["fields"]),"token":r.json()["token"]}
    assert other.post(URL+"apply",headers=oh,files=files,data=data).status_code==409
    assert c.post(URL+"apply",headers=h,files=files,data=data).is_success
    assert c.post(URL+"apply",headers=h,files=files,data=data).status_code==409
    assert other.get(ITEMS+"?search=00125").json()["items"]==[]
    item=c.get(ITEMS+"?search=00125").json()["items"][0]
    assert item["sku"]=="00125" and item["stock"]["Centro"]["qty"]=="0.00"
    assert item["stock"]["Norte"]["qty"]=="4.00"
    export=c.get(URL+"file?kind=export").content
    check=c.post(URL+"preview",headers=h,files={"file":("x.xlsx",export)}).json()
    assert check["unchanged"]>=2 and check["errors"]==0 and not check["token"]
    with d1_env["SessionLocal"]() as db:
        assert db.query(AuditLogModel).filter_by(event_type="CATALOG_IMPORTED").count()==1
    assert c.post(URL+"sandbox",headers=h,data={"mode":"epos_demo"}).json()["sample"]
    assert not other.get(URL+"sandbox").json()["sample"]
    assert not c.post(URL+"sandbox",headers=h,data={"mode":"manual"}).json()["sample"]


def test_conflicts_and_roles(d1_env):
    c,h=_login("ventas@tallernorte.mx")
    other,oh=_login("ventas@clinicasur.mx")
    obj=dict(sku="test",name="Kit",unit_price=10)
    item=c.post(ITEMS,headers=h,json=obj).json()
    assert other.post(ITEMS,headers=oh,json=obj).status_code==201
    assert c.post(ITEMS,headers=h,json=obj).status_code==409
    def preview(lines):
        return c.post(URL+"preview",headers=h,files={"file":("a.csv",("SKU;Nombre;Precio\n"+lines).encode())})
    assert preview("test;Kit;14\nTEST;Kit;12").json()["errors"]==1
    assert preview("B;Árbol;-1").json()["errors"]==1
    raw="test;Kit;15"
    data=preview(raw).json()
    assert data["updated"]==1
    url=ITEMS+"/"+str(item["id"])
    assert c.patch(url,headers=h,json={"unit_price":25}).is_success
    assert c.post(URL+"apply",headers=h,data={"token":data["token"]},
        files={"file":("a.csv",("SKU;Nombre;Precio\n"+raw).encode())}).status_code==409
    with d1_env["SessionLocal"]() as db:
        db.get(CommerceItemModel,item["id"]).external_id="protected"
        db.commit()
    assert preview(raw).json()["errors"]==1
    assert c.patch(url,headers=h,json={"unit_price":50}).status_code==422
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel,d1_env["u_a"]).role="SALES_AGENT"
        db.commit()
    assert preview(raw).status_code==403
    assert c.get(URL+"file?kind=export").status_code==403


def test_three_installments_and_close(d1_env):
    c,h=_login("ventas@tallernorte.mx")
    cid=d1_env["cust_a_id"]
    quote=c.post(BASE+"/quotes",headers=h,json=dict(customer_id=cid,status="closed_won",
        items=[dict(description="Servicio",quantity=1,unit_price=6000)])).json()
    sale=c.post(BASE+f"/quotes/{quote['id']}/sale",headers=h,json=dict(
        key=str(uuid4()),amount=150000,expected_total=600000,method="cash",months=3,
        first_due=local_day().isoformat(),customer_id=cid)).json()
    url=BASE+f"/sales/{sale['id']}/payments"
    other,oh=_login("ventas@clinicasur.mx")
    for balance in (450000,300000,150000):
        body=dict(key=str(uuid4()),amount=150000,expected_balance=balance,method="cash")
        assert other.post(url,headers=oh,json=body).status_code==404
        sale=c.post(url,headers=h,json=body).json()
        assert sale["balance"]==balance-150000
        assert c.post(url,headers=h,json=body).json()==sale
    assert len(sale["payments"])==4
    close=BASE+"/cash-close"
    summary=c.get(close).json()
    assert summary["amounts"]["cash"]==600000
    assert c.post(close,headers=h,json=dict(day=summary["day"],revision=0,
        counted=600000,expected=summary["amounts"])).json()["difference"]==0
