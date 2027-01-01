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
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel,d1_env["u_a"]).role="SALES_AGENT"
        db.commit()
    denied=dict(key=str(uuid4()),amount=150000,expected_balance=450000,method="cash")
    assert c.post(url,headers=h,json=denied).status_code==403
    assert c.get(BASE+"/cash-close").status_code==403
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel,d1_env["u_a"]).role="OPERATIONS_OFFICER"
        db.commit()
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


def test_mapped_preview_changes_and_invalid_files(d1_env):
    c,h=_login("ventas@tallernorte.mx")
    files={"file":("items.csv","Clave,Artículo,Costo\n0006,Montaje,250.75".encode())}
    form=dict(columns=json.dumps(["sku","name","unit_price"]))
    assert not c.post(URL+"preview",headers=h,files=files).json()["token"]
    preview=c.post(URL+"preview",headers=h,files=files,data=form).json()
    assert preview["created"]==1
    assert not c.get(ITEMS+"?search=0006").json()["items"]
    assert c.post(URL+"apply",headers=h,files=files,data=dict(form,token=preview["token"])).is_success
    files={"file":("items.csv","Clave,Artículo,Costo\n0006,Montaje,260.00".encode())}
    preview=c.post(URL+"preview",headers=h,files=files,data=form).json()
    assert preview["updated"]==1
    assert c.post(URL+"apply",headers=h,files=files,data=dict(form,token=preview["token"])).is_success
    assert c.get(ITEMS+"?search=0006").json()["items"][0]["unit_price"]==260
    for name in ["invalid.xls","invalid.xlsx"]:
        assert c.post(URL+"preview",headers=h,files={"file":(name,b"bad")}).status_code==422


def test_sensitive_audit_fields_and_disabled_owner(d1_env):
    import pytest
    from fastapi import HTTPException
    from dependencies.auth import resolve_tenant_owner_user_id
    from services.audit import record_audit_event
    with d1_env["SessionLocal"]() as db:
        user=db.get(UserModel,d1_env["u_a"])
        record_audit_event(db,"CATALOG_CHECK","catalog","SUCCESS",actor=user,
            details={"Config_JSON":{"private":1},"CURP":"hidden","count":5})
        row=db.query(AuditLogModel).filter_by(event_type="CATALOG_CHECK").one()
        assert json.loads(row.details_json)=={"count":"5"}
        user.is_active=False
        db.flush()
        with pytest.raises(HTTPException) as caught:
            resolve_tenant_owner_user_id(db,user.tenant_id,user.id,user.id)
        assert caught.value.status_code==404


def test_mobile_import_preview_and_reset():
    from tests.test_broker_frontend import _run_cdp_eval
    result=_run_cdp_eval("""(async()=>{
        const get=id=>document.getElementById('cc-'+id);
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE']};
        let commits=0;
        window.fetch=async (url,options)=>{
            if(url.endsWith('/preview'))return Response.json({created:1,updated:0,unchanged:0,errors:0,
                token:'ok',header:['SKU'],fields:['sku'],labels:{sku:'SKU'},
                report:[{row:2,code:'001',price:'99',name:'<em>Test</em>',status:'created',
                    stock_changes:[{branch:'<em>Centro</em>',before:'4.00',after:'0.00',at:'2025-01-01T10:00:00Z'}]}]});
            if(url.endsWith('/apply'))commits++;
            return Response.json({items:[],mode:'manual',sample:[]});
        };
        await loadCatalogPage();
        const input=get('upload-sheet');
        const dt=new DataTransfer();
        dt.items.add(new File(['abc'],'test.csv'));
        input.files=dt.files;
        input.dispatchEvent(new Event('change'));
        get('review').click();
        for(let i=0;i<40 && get('import').hidden;i++)await new Promise(r=>setTimeout(r,15));
        const ok=!get('bulk').hidden&&!get('import').hidden&&!get('report').querySelector('em') &&
            get('report').textContent.includes('4.00 → 0.00') && get('report').textContent.includes('UTC');
        get('map').querySelector('select').dispatchEvent(new Event('change',{bubbles:true}));
        const reset=get('import').hidden;
        currentUser.role='SALES_AGENT';
        await loadCatalogPage();
        return {ok,reset,hidden:get('bulk').hidden,clean:!input.files.length,commits};
    })()""",viewport_width=390)
    assert result==dict(ok=True,reset=True,hidden=True,clean=True,commits=0)


def test_reject_older_stock_and_service_counts(d1_env):
    c,h=_login("ventas@tallernorte.mx")
    def upload(date,kind="producto",token=None):
        text=f"SKU,Nombre,Precio,Stock:Sur,Fecha UTC,Tipo\n010,Kit,50,4,{date},{kind}"
        return c.post(URL+("apply" if token else "preview"),headers=h,
            files={"file":("kit.csv",text.encode())},data={"token":token} if token else {}).json()
    assert upload("2025-06-02","servicio")["errors"]==1
    token=upload("2025-06-02")["token"]
    assert upload("2025-06-02",token=token)["created"]==1
    assert upload("2025-06-01")["errors"]==1
    assert upload("2025-06-02")["unchanged"]==1


def test_catalog_pages_exact_codes_and_scope(d1_env):
    client, _ = _login("ventas@tallernorte.mx")
    other, _ = _login("ventas@clinicasur.mx")
    with d1_env["SessionLocal"]() as db:
        db.add_all(CommerceItemModel(
            tenant_id=d1_env["t_a"], item_type="product", unit_price=i,
            name="Llanta", sku=f"00{i:04d}", barcode=f"B{i:04d}",
            brand="MÉXICO", attributes="205/55 R16",
        ) for i in range(5000))
        db.add_all([
            CommerceItemModel(tenant_id=d1_env["t_a"], name="A 004999", unit_price=20,
                              description="Revisión 50%_a"),
            CommerceItemModel(tenant_id=d1_env["t_a"], name="Oculto", unit_price=1, is_active=False),
            CommerceItemModel(tenant_id=d1_env["t_b"], name="Privado", sku="004999", unit_price=9),
        ])
        db.commit()

    def page(**params):
        response = client.get(ITEMS, params={"limit": 24, **params})
        assert response.is_success, response.text
        return response.json()

    first = page(item_type="product")
    assert first["total"] == 5000 and len(first["items"]) == 24
    assert first["items"][-1]["sku"] == "000023"
    assert page(item_type="product", offset=24)["items"][0]["sku"] == "000024"
    assert len(page(item_type="product", offset=4992)["items"]) == 8
    assert page(offset=5001) == {"items": [], "total": 5001}
    exact = page(search="004999", limit=1)
    assert exact["total"] == 2 and exact["items"][0]["unit_price"] == 4999
    assert page(search="b4999")["items"][0]["sku"] == "004999"
    assert page(search="mexico")["total"] == page(search="205/55")["total"] == 5000
    assert page(search="revision")["total"] == page(search="%")["total"] == page(search="_")["total"] == 1
    assert page(search="Oculto")["total"] == page(search="Privado")["total"] == 0
    assert other.get(ITEMS+"?limit=24&search=004999").json()["items"][0]["name"] == "Privado"
    for query in ("limit=0", "limit=101", "offset=-1"):
        assert client.get(ITEMS+"?"+query).status_code == 422
