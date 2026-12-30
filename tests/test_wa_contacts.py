"""Disposable, signed inbound events. Never contact Meta or send WhatsApp messages."""
import time
import pytest

from models import (AuditLogModel, CustomerModel, InboxMessage, WhatsAppContactLink,
                    WhatsAppInboxEvent, UserModel)
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_wa_inbox import CONTACT, PHONE, QUEUE, ROOT, msg, post, setup


def deliver(c, key, **fields):
    assert post(c, msg(key, timestamp=str(int(time.time())), **fields)).is_success


def pending(c):
    return c.get(QUEUE).json()["items"]


def action(c, name="link"):
    return f"{QUEUE}/{pending(c)[0]['id']}/{name}"


def test_remember_is_explicit_and_revocable(setup, d1_env):
    (c, h), _ = setup
    info = dict(CONTACT, contact_id=d1_env["cust_a_id"])
    deliver(c, "old")
    assert c.post(action(c), headers=h, json=info).is_success
    deliver(c, "review")
    path = action(c)
    saved = c.post(path, headers=h, json=dict(info, remember=True))
    assert saved.is_success, saved.text
    tid = saved.json()["id"]
    url = f"/api/inbox/threads/{tid}"
    prior = c.get(url).json()
    assert prior["remembered"] and len(prior["messages"]) == 2
    assert c.patch(url, headers=h, json=dict(state="resolved", last_id=prior["messages"][-1]["id"])).is_success
    deliver(c, "new")
    deliver(c, "new")
    assert not pending(c)
    detail = c.get(url).json()
    assert detail["state"] == "pending"
    assert [m["auto_linked"] for m in detail["messages"]] == [False, False, True]
    with d1_env["SessionLocal"]() as db:
        assert db.query(AuditLogModel).filter_by(event_type="WA_INBOX_AUTO_LINK").count() == 1
        assert db.query(WhatsAppInboxEvent).filter_by(auto_linked=True).one().body is None
    forget = ROOT + f"/threads/{tid}/forget"
    request = dict(confirm=True, source_key=prior["remembered"])
    other, oh = _login("ventas@clinicasur.mx")
    assert other.post(forget, headers=oh, json=request).status_code == 404
    assert c.post(forget, json=request).status_code == 403
    assert c.post(forget, headers=h, json=dict(request, source_key="a"*36)).status_code == 404
    assert c.post(forget, headers=h, json=request).is_success
    assert not c.get(url).json()["remembered"]
    deliver(c, "back")
    assert len(pending(c)) == 1 and len(c.get(url).json()["messages"]) == 3


@pytest.mark.parametrize("change", ["identity", "owner", "shared", "inactive", "phone", "stop"])
def test_unsafe_sender_stays_private(setup, d1_env, change):
    (c, h), _ = setup
    deliver(c, "initial", from_user_id="sender-one")
    info = dict(CONTACT, contact_id=d1_env["cust_a_id"], remember=True)
    assert c.post(action(c), headers=h, json=info).is_success
    extra = dict(from_user_id="sender-one")
    if change == "identity":
        extra["from_user_id"] = "sender-two"
    if change == "stop":
        extra["text"] = {"body": "BAJA"}
    if change == "shared":
        result = c.post("/api/customers", headers=h, json=dict(first_name="Sol", last_name="Luna",
                        phone_primary="5544330012", phone_secondary=PHONE))
        assert result.is_success, result.text
    with d1_env["SessionLocal"]() as db:
        if change == "owner":
            db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
        person = db.get(CustomerModel, d1_env["cust_a_id"])
        if change == "inactive":
            person.status = "INACTIVE"
        if change == "phone":
            person.phone_primary_normalized = "5544330011"
        db.commit()
    deliver(c, "later", **extra)
    deliver(c, "next", from_user_id="sender-one")
    with d1_env["SessionLocal"]() as db:
        assert not db.query(WhatsAppContactLink).count()
        assert db.query(InboxMessage).count() == 1
        assert db.query(WhatsAppInboxEvent).filter_by(message_key=None).count() == 2


def test_create_customer_from_private_queue(setup, d1_env):
    (c, h), _ = setup
    info = dict(first_name=" Ana ", last_name=" Luna ", email="a@example.org", confirm=True, remember=True)
    deliver(c, "duplicate")
    assert c.post(action(c,"customer"), headers=h, json=info).status_code == 409
    phone = "12025550123"
    deliver(c, "new", **{"from": phone})
    path = action(c, "customer")
    assert c.post(path, json=info).status_code == 403
    other, oh = _login("ventas@clinicasur.mx")
    assert other.post(path, headers=oh, json=info).status_code == 404
    for bad in (dict(first_name=" "), dict(email="bad"), dict(phone_primary=PHONE), dict(remember="true")):
        assert c.post(path, headers=h, json={**info, **bad}).status_code == 422
    assert c.post(path, headers=h, json=dict(info,confirm=False)).status_code == 403
    saved = c.post(path, headers=h, json=info)
    assert saved.is_success, saved.text
    assert c.post(path, headers=h, json=info).status_code == 404
    deliver(c, "next", **{"from": phone})
    assert len(pending(c)) == 1
    detail = c.get("/api/inbox/threads/"+str(saved.json()["id"])).json()
    assert detail["person"]["name"] == "Ana Luna" and detail["remembered"]
    assert len(detail["messages"]) == 2
    with d1_env["SessionLocal"]() as db:
        customer = db.query(CustomerModel).filter_by(phone_primary="+"+phone).one()
        assert customer.email == "a@example.org" and customer.tenant_id == d1_env["t_a"]
        assert db.query(AuditLogModel).filter_by(event_type="CUSTOMER_CREATED").count() == 1
    deliver(c, "conflict", **{"from": "12025550122"})
    assert c.post(action(c,"customer"), headers=h, json=info).status_code == 409
    assert c.post(action(c,"customer"), headers=h, json=dict(info, email=None, remember=False)).is_success


def test_create_rollback_and_numberless(setup, d1_env):
    (c, h), _ = setup
    info = dict(first_name="Lia", last_name="Paz", confirm=True, remember=True)
    no_phone = msg("private", from_user_id="private-sender")
    del no_phone["from"]
    assert post(c, no_phone).is_success
    assert c.post(action(c,"customer"), headers=h, json=info).status_code == 422
    deliver(c, "opted-out", text={"body":"STOP"}, **{"from":"12025550133"})
    assert c.post(action(c,"customer"), headers=h, json=info).status_code == 409
    with d1_env["SessionLocal"]() as db:
        assert db.query(CustomerModel).count() == 1 and db.query(InboxMessage).count() == 0
        assert not db.query(AuditLogModel).filter_by(event_type="CUSTOMER_CREATED").count()
    assert len(pending(c)) == 2


@pytest.mark.parametrize("width", [375, 1280])
def test_browser_create_remember_forget(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click(), checks={}, writes=[];
        async function wait(fn){
            for(let i=0;i<160;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        }
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],full_name:'Test'};
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        document.cookie='csrf_token=demo; path=/';
        const base='/api/inbox/whatsapp/pending', saved='f5015430-bf92-4357-98a2-07228f554d69';
        const person={id:5,kind:'customer',name:'Ana Luna',code:'CUST-55',phone:'12025550123',state:'ACTIVE'};
        const message={id:90,phone:person.phone,body:'Consulta <b>texto</b>',created:'2026-10-01T11:30:00Z'};
        let copied='';
        Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>copied=text}});
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST')writes.push([url,JSON.parse(opts.body)]);
            if(url===base+'?summary=true')return Response.json({enabled:true,count:1});
            if(url===base)return Response.json({enabled:true,items:[message]});
            if(url===base+'/90/customer')return Response.json({id:55});
            if(url==='/api/inbox/threads/55')return Response.json({
                id:55,person,channel:'whatsapp',state:'pending',remembered:writes.length===1?saved:null,
                messages:[{...message,auto_linked:true,direction:'incoming',author:'Test'}]
            });
            return Response.json({items:[]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait(()=>get('#ib-wa-review')?.textContent.includes('(1)'));
        click('#ib-wa-review');
        await wait(()=>get('.ib-wa-new'));
        click('.ib-wa-new');
        const form=get('#ib-wa-create-form'), modal=get('#ib-dialog');
        checks.phone=form.querySelector('input[readonly]').value==='+12025550123';
        click('#ib-wa-remember');
        checks.required=!writes.length;
        click('#ib-wa-create-form summary');
        click('#ib-wa-copy');
        await wait(()=>copied);
        checks.copy=copied.includes('nombre')&&!writes.length&&!copied.includes('12025550123');
        checks.fit=modal.scrollWidth<=modal.clientWidth+1;
        form.elements.first_name.value='Ana';
        form.elements.last_name.value='Luna';
        click('#ib-wa-remember');
        click('#ib-wa-remember');
        await wait(()=>get('#ib-wa-forget'));
        checks.post=writes.length===1&&writes[0][0]===base+'/90/customer'&&writes[0][1].remember===true&&
           writes[0][1].email===null&&!('phone' in writes[0][1]);
        checks.auto=get('.ib-log').textContent.includes('Vínculo guardado')&&!get('.ib-log b');
        checks.receiveOnly=!get('#ib-wa-reply') && get('#ib-wa-actions').textContent.includes('Solo recepción');
        click('.ib-more summary');
        click('#ib-wa-forget');
        click('#ib-wa-forget-confirm');
        await wait(()=>!get('#ib-wa-forget'));
        checks.forget=writes.length===2&&writes[1][0]==='/api/inbox/whatsapp/threads/55/forget'&&writes[1][1].source_key===saved;
        return checks;
    })()""", viewport_width=width)
    assert result and all(result.values()), result


def test_no_retroactive_routing_or_cross_line_delivery(setup, d1_env):
    (c, h), _ = setup
    info = dict(CONTACT, contact_id=d1_env["cust_a_id"])
    deliver(c, "before")
    old = action(c)
    deliver(c, "confirmed")
    saved = c.post(action(c), headers=h, json=dict(info, remember=True)).json()
    assert len(pending(c)) == 1
    assert c.post(old, headers=h, json=info).is_success
    assert post(c, msg("late", timestamp=str(int(time.time())-900))).is_success
    assert post(c, msg("other", timestamp=str(int(time.time()))), account="654322", phone="123457").is_success
    deliver(c, "after")
    assert len(pending(c)) == 1
    other, _ = _login("ventas@clinicasur.mx")
    assert len(pending(other)) == 1
    detail = c.get("/api/inbox/threads/"+str(saved["id"])).json()
    assert detail["remembered"] and len(detail["messages"]) == 3
    assert detail["messages"][-1]["auto_linked"]


def test_country_prefix_never_overrides_identity(setup, d1_env):
    (c, h), _ = setup
    info = dict(CONTACT, contact_id=d1_env["cust_a_id"], remember=True)
    with d1_env["SessionLocal"]() as db:
        db.get(CustomerModel, d1_env["cust_a_id"]).phone_primary = "+"+PHONE
        db.commit()
    deliver(c, "country", **{"from":"15544332211"})
    assert c.post(action(c), headers=h, json=info).status_code == 409
    assert len(pending(c)) == 1 and not c.get("/api/inbox/threads").json()["items"]
