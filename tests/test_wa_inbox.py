"""INBOX-04 with disposable tenants and locally signed Meta fixtures only."""
import hashlib
import hmac
import json
import time
from uuid import uuid4

import pytest

from models import (AuditLogModel, InboxMessage, InboxThread, TenantModel,
                    UserModel, WhatsAppInboxEvent)
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login

ROOT = "/api/inbox/whatsapp"
QUEUE = ROOT + "/pending"
HOOK = ROOT + "/webhook"
SECRET = "fixture-inbox-secret-only-12345"
TOKEN = "verification-for-fixtures-only"
PHONE = "525544332211"
CONTACT = dict(kind="customer", code="CUST-90001", confirm=True)


@pytest.fixture
def setup(d1_env, monkeypatch):
    routes = [dict(tenant_id=d1_env[key], phone_id=phone, waba_id=account)
              for key, phone, account in (("t_a", "123456", "654321"), ("t_b", "123457", "654322"))]
    monkeypatch.setenv("WA_INBOX_ENABLED", "true")
    monkeypatch.setenv("WA_INBOX_APP_SECRET", SECRET)
    monkeypatch.setenv("WA_INBOX_VERIFY_TOKEN", TOKEN)
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps(routes))
    monkeypatch.delenv("WA_PILOT_ENABLED", raising=False)
    return _login("ventas@tallernorte.mx"), routes


def msg(uid="wamid.1", **kw):
    item = {"id": uid, "type": "text", "timestamp": str(int(time.time()) - 30), "from": PHONE,
            "text": {"body": "¿Hay cita? <b>Prueba</b>"}}
    item.update(kw)
    return item


def post(client, *messages, phone="123456", account="654321", secret=SECRET, statuses=()):
    payload = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": phone}, "messages": messages, "statuses": statuses}
    body = json.dumps({"object": "whatsapp_business_account", "entry": [
        {"id": account, "changes": [{"field": "messages", "value": payload}]}]}).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(HOOK, content=body, headers={"X-Hub-Signature-256": "sha256=" + sig})


def test_reception_off_by_default_signature_and_mapping(setup, monkeypatch, d1_env):
    (c, _), routes = setup
    q = {"hub.mode": "subscribe", "hub.challenge": "123", "hub.verify_token": TOKEN}
    assert c.get(HOOK, params=q).text == "123"
    assert c.get(HOOK, params={**q, "hub.verify_token": "bad"}).status_code == 403
    assert post(c, msg(), secret="wrong").status_code == 403
    assert post(c, msg(), account="654322").status_code == 200
    assert post(c, msg(), phone="123457").status_code == 200
    assert post(c, msg(type="image"), msg(timestamp="not a date"), msg(text={"body": " "}),
                msg(**{"from": None}), msg(from_user_id=[]), msg(text={"body": "\0"})).status_code == 200
    assert not c.get(QUEUE).json()["items"]
    with d1_env["SessionLocal"]() as db:
        db.get(TenantModel, d1_env["t_b"]).is_active = False
        db.commit()
    assert post(c, msg(), account="654322", phone="123457").is_success
    with d1_env["SessionLocal"]() as db:
        assert db.query(WhatsAppInboxEvent).count() == 0
    for bad in ("broken", json.dumps([routes[0], {**routes[1], "phone_id": "123456"}]),
                json.dumps(routes + [routes[0]])):
        monkeypatch.setenv("WA_INBOX_BINDINGS", bad)
        assert post(c, msg()).status_code == 404
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps(routes))
    monkeypatch.setenv("WA_PILOT_ENABLED", "true")
    monkeypatch.setenv("WA_PILOT_BINDINGS", json.dumps([routes[0]]))
    assert post(c, msg()).status_code == 404
    monkeypatch.delenv("WA_PILOT_ENABLED")
    monkeypatch.delenv("WA_INBOX_ENABLED")
    assert c.get(QUEUE).json() == {"enabled": False}
    assert post(c, msg()).status_code == 404
    assert c.get(HOOK, params=q).status_code == 403


def test_one_test_sender_only_before_storage(setup, d1_env, monkeypatch):
    from models import WhatsAppInboxBlock
    from services import wa_replies
    (c, _), routes = setup
    monkeypatch.setattr("services.wa_webhook.is_production", lambda: True)
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([dict(routes[0], test_from=PHONE)]))
    monkeypatch.setattr(wa_replies, "receipt", lambda *a: pytest.fail("Test channel processed a receipt"))
    params = {"hub.mode": "subscribe", "hub.challenge": "123", "hub.verify_token": TOKEN}
    assert c.get(HOOK, params=params).text == "123"
    assert post(c, msg(), secret="bad").status_code == 403
    assert post(c, msg("other"), phone="123457", account="654322").is_success
    batch = (
        msg("same-suffix", **{"from": "1" + PHONE[1:]}, text={"body": "STOP"}),
        msg("hidden", **{"from": None}, from_user_id="id.123"),
        msg("group", group_id="abc"), msg("img", type="image"),
        msg("valid", from_user_id="id.123"), msg("valid"),
    )
    for _ in range(2):
        assert post(c, *batch, statuses=[{"id": "a", "status": "read"}]).is_success
    assert len(c.get(QUEUE).json()["items"]) == 1
    assert _login("ventas@clinicasur.mx")[0].get(QUEUE).json() == {"enabled": False}
    with d1_env["SessionLocal"]() as db:
        event = db.query(WhatsAppInboxEvent).one()
        assert (event.tenant_id, event.provider_id, event.phone) == (d1_env["t_a"], "valid", PHONE)
        assert db.query(WhatsAppInboxBlock).count() == db.query(InboxThread).count() == 0


def test_test_route_fails_closed(setup, monkeypatch):
    from services.wa_webhook import bindings
    (c, _), routes = setup
    row = dict(routes[0], test_from=PHONE)
    monkeypatch.setenv("RENDER", "true")
    for invalid in ([routes[0]], [row, routes[1]], [row, dict(routes[1], test_from=PHONE)],
                    *([dict(row, test_from=x)] for x in (None, 1234567, "", "*", "1234", "+" + PHONE, [PHONE]))):
        monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps(invalid))
        assert bindings() == {}
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([row]))
    assert bindings() == {row["tenant_id"]: ("654321", "123456")}
    for flag in ("WA_INBOX_SEND", "WA_INBOX_REMINDERS", "WA_PILOT_SEND", "WA_PILOT_ENABLED"):
        with monkeypatch.context() as ctx:
            ctx.setenv(flag, "true")
            assert bindings() == {}
            assert post(c, msg()).status_code == 404


def test_manual_confirmation_replay_audit_and_shared_phone(setup, d1_env):
    (c, h), _ = setup
    data = dict(CONTACT, contact_id=d1_env["cust_a_id"])
    assert post(c, msg(), msg(), msg("wamid.2")).is_success
    res = c.get(QUEUE)
    assert res.headers["cache-control"] == "no-store"
    assert all(x not in res.text for x in (SECRET, TOKEN, "wamid.", "654321"))
    items = res.json()["items"]
    assert len(items) == 2 and items[0]["phone"] == PHONE
    assert c.get(QUEUE+"?summary=true").json() == {"enabled": True, "count": 2}
    assert c.get("/api/inbox/threads").json()["items"] == []
    assert c.get("/api/inbox/summary").json()["unread"] == 0
    path = QUEUE + f"/{items[-1]['id']}/link"
    assert c.post(path, json=data).status_code == 403
    assert c.post(path, headers=h, json={**data, "confirm": False}).status_code == 403
    assert c.post(path, headers=h, json={**data, "tenant_id": 1}).status_code == 422
    assert c.post(path, headers=h, json={**data, "code": "stale"}).status_code == 409
    saved = c.post(path, headers=h, json=data)
    assert saved.status_code == 200, saved.text
    thread = saved.json()["id"]
    assert post(c, msg()).is_success
    assert c.post(path, headers=h, json=data).json() == saved.json()
    assert c.get(QUEUE).json()["items"] == items[:1]
    assert c.get("/api/inbox/summary").json()["unread"] == 1
    url = f"/api/inbox/threads/{thread}"
    detail = c.get(url).json()
    assert detail["state"] == "pending" and detail["person"]["id"] == data["contact_id"]
    assert len(detail["messages"]) == 1
    one = detail["messages"][0]
    assert one["source"] == "whatsapp_cloud" and one["direction"] == "incoming"
    assert one["body"] == items[-1]["body"] and one["created"] == items[-1]["created"]
    assert c.patch(url, headers=h, json={"state": "resolved", "last_id": one["id"]}).is_success
    assert c.post("/api/inbox/messages", headers=h, json=dict(
        kind="customer", contact_id=data["contact_id"], channel="whatsapp", direction="note",
        body="Solo para el equipo", request_key=str(uuid4()))).is_success
    assert c.post(QUEUE + f"/{items[0]['id']}/link", headers=h, json=data).json() == {"id": thread}
    after = c.get(url).json()
    assert after["state"] == "pending"
    assert [row["source"] for row in after["messages"]] == ["whatsapp_cloud", "manual", "whatsapp_cloud"]
    with d1_env["SessionLocal"]() as db:
        audits = db.query(AuditLogModel).filter_by(event_type="WA_INBOX_LINK").all()
        assert len(audits) == 2 and all(x.actor_user_id == d1_env["u_a"] and not x.details_json for x in audits)
        assert all(x.body is None and x.message_key for x in db.query(WhatsAppInboxEvent))


def test_numberless_contact_isolation_roles_and_conflicts(setup, d1_env, monkeypatch):
    (c, h), routes = setup
    other, oh = _login("ventas@clinicasur.mx")
    m = msg(from_user_id="US.TEST-ID-987654")
    del m["from"]
    assert post(c, m).is_success
    item = c.get(QUEUE).json()["items"][0]
    assert item["phone"] is None and item["sender_hint"] == "987654"
    assert "US.TEST-ID" not in c.get(QUEUE).text
    path = QUEUE + f"/{item['id']}/link"
    data = dict(CONTACT, contact_id=d1_env["cust_a_id"])
    assert other.get(QUEUE).json()["items"] == []
    assert other.post(path, headers=oh, json=data).status_code == 404
    assert post(c, m, account="654322", phone="123457").is_success
    second = other.get(QUEUE).json()["items"][0]
    assert other.post(QUEUE + f"/{second['id']}/link", headers=oh, json=data).status_code == 404
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([{**routes[0], "phone_id": "234567"}]))
    assert c.get(QUEUE).json()["items"] == []
    assert c.post(path, headers=h, json=data).status_code == 404
    # A delayed retry after sender reassignment cannot surface in the second company.
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([{**routes[0], "tenant_id": d1_env["t_b"]}]))
    assert post(c, m).is_success
    assert other.get(QUEUE).json()["items"] == []
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps(routes))
    p = c.post("/api/leads", headers=h, json=dict(first_name="Diego", last_name="Morales",
                                                   phone_primary="55 9000 1122")).json()
    contact = dict(kind="lead", contact_id=p["id"], code=p["lead_number"], confirm=True)
    assert c.post(path, headers=h, json=contact).is_success
    assert c.post(path, headers=h, json=data).status_code == 409
    assert not other.get("/api/inbox/threads").json()["items"]
    assert post(c, msg("new")).is_success
    with d1_env["SessionLocal"]() as db:
        assert db.query(InboxMessage).count() == db.query(InboxThread).count() == 1
        db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
        db.commit()
    assert c.get(QUEUE).status_code == 403
    assert c.post(path.replace("/link", "/stop"), headers=h, json={"confirm":True}).status_code == 403
    assert c.post(path, headers=h, json=data).status_code == 403
    assert len(c.get("/api/inbox/threads").json()["items"]) == 1


def test_queue_cursor_does_not_skip_on_arrival(setup):
    (c, _), _ = setup
    assert post(c, *[msg(str(n)) for n in range(23)]).is_success
    first = c.get(QUEUE).json()
    assert len(first["items"]) == 20 and first["more"]
    assert post(c, msg("more")).is_success
    after = c.get(QUEUE, params={"before": first["items"][-1]["id"]}).json()
    assert not after["more"] and len(after["items"]) == 3
    assert after["items"][0]["id"] < first["items"][-1]["id"]


@pytest.mark.parametrize("width", [390, 1280])
def test_inbox_review_in_browser(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        async function wait(fn){
            for(let n=0;n<150;n++){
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
        const base='/api/inbox/whatsapp/pending',writes=[];
        const person={id:5,kind:'customer',name:'Ana <em>test</em>',code:'CUST-55',
                      phone:'5555550000',shared_phone:true,state:'ACTIVE'};
        const message={id:88,phone:null,sender_hint:'ABC234',body:'Hola <b>texto</b> '+'x'.repeat(130),
                       created:'2026-10-01T11:30:00Z'};
        let delay, deferred=false;
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST')writes.push([url, JSON.parse(opts.body)]);
            if(url===base+'?summary=true')return Response.json({enabled:true,count:1});
            if(url===base){
                if(deferred)await new Promise(resolve=>delay=resolve);
                return Response.json({enabled:true,items:[message]});
            }
            if(url.startsWith('/api/directory?active_only=true&'))return Response.json({items:[person]});
            if(url===base+'/88/link')return Response.json({id:44});
            if(url==='/api/inbox/threads/44')return Response.json({
                id:44,person,channel:'whatsapp',state:'pending',
                messages:[{...message,source:'whatsapp_cloud',direction:'incoming',author:'Rosa'}]
            });
            return Response.json({items:[]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait(()=>get('#ib-wa-review')?.textContent.includes('(1)'));
        const check={};
        click('#ib-wa-review');
        await wait(()=>get('.ib-wa-source'));
        const modal=get('#ib-dialog');
        check.safe=modal.innerText.includes('ABC234')&&!get('#ib-dialog b')&&modal.innerText.includes('<b>texto');
        check.fit=modal.scrollWidth<=modal.clientWidth+1;
        click('.ib-wa-source');
        const input=get('#ib-find');
        input.value='Ana';input.dispatchEvent(new Event('input'));
        await wait(()=>get('#ib-pick0'));
        check.shared=get('#ib-pick0').innerText.includes('Teléfono compartido')&&!get('#ib-dialog em');
        click('#ib-pick0');
        check.confirm=modal.innerText.includes('CUST-55')&&!get('#ib-dialog em')&&!writes.length;
        click('#ib-wa-confirm');
        click('#ib-wa-confirm');
        await wait(()=>get('.ib-log article'));
        check.link=writes.length===1&&writes[0][0]===base+'/88/link'&&writes[0][1].confirm===true&&
            writes[0][1].contact_id===5&&writes[0][1].code==='CUST-55';
        check.source=get('.ib-log article').textContent.includes('WhatsApp · Vinculó · Rosa')&&!get('.ib-log b');
        click('#ib-back');
        click('#ib-wa-review');
        await wait(()=>get('.ib-wa-optout'));
        click('.ib-wa-optout');
        check.privacy=!get('#ib-dialog b') && !get('#ib-wa-confirm') && writes.length===1;
        const stop=get('#ib-wa-withdraw');
        stop.click();stop.click();
        await wait(()=>modal.textContent.includes('Baja registrada'));
        check.withdraw=writes.length===2 && writes[1][0]===base+'/88/stop' &&
            JSON.stringify(writes[1][1])==='{"confirm":true}';
        click('#ib-close');
        deferred=true;
        click('#ib-wa-review');
        await wait(()=>delay);
        Inbox.configure(null);
        delay();
        await new Promise(r=>setTimeout(r,25));
        check.cleared=!get('#tab-inbox').textContent&&!modal.textContent&&!modal.open&&writes.length===2;
        return check;
    })()""", viewport_width=width)
    assert result and all(result.values()), result


def test_private_withdrawal_before_linking_without_outbound_access(setup, d1_env, monkeypatch):
    (owner, h), _ = setup
    monkeypatch.delenv("WA_INBOX_SEND", raising=False)
    other, oh = _login("ventas@clinicasur.mx")
    assert post(owner, msg(text={"body": "Por favor, quítenme de su lista."})).is_success
    item = owner.get(QUEUE).json()["items"][0]
    path = f"{QUEUE}/{item['id']}"
    consent = dict(confirm=True)
    assert owner.post(path+"/stop", json=consent).status_code == 403
    assert owner.post(path+"/stop", headers=h, json=dict(confirm=False)).status_code == 403
    assert owner.post(path+"/stop", headers=h, json=dict(confirm=True, phone=PHONE)).status_code == 422
    assert other.post(path+"/stop", headers=oh, json=consent).status_code == 404
    for _ in range(2):
        assert owner.post(path+"/stop", headers=h, json=consent).json() == {"blocked": True}
    assert owner.get(QUEUE).json()["items"] == [item]
    assert owner.get("/api/inbox/summary").json()["unread"] == 0
    assert owner.get("/api/inbox/threads").json()["items"] == []
    from models import WhatsAppInboxBlock
    with d1_env["SessionLocal"]() as db:
        assert db.query(WhatsAppInboxBlock).one().tenant_id == d1_env["t_a"]
        event = db.query(AuditLogModel).filter_by(event_type="WA_INBOX_STOP").one()
        assert event.actor_user_id == d1_env["u_a"] and not event.details_json
        assert db.query(InboxMessage).count() == 0
    # Even a later deliberate link cannot present a manual contact shortcut after withdrawal.
    data = dict(CONTACT, contact_id=d1_env["cust_a_id"])
    saved = owner.post(path+"/link", headers=h, json=data).json()
    assert owner.post(path+"/stop", headers=h, json=consent).status_code == 404
    view = owner.get("/api/inbox/threads/"+str(saved["id"])).json()
    assert view["whatsapp"] is None and view["pause_external"]
