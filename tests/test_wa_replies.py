"""Inbox response contract. All provider requests are intercepted with synthetic events."""
import json
from datetime import timedelta
from uuid import uuid4

import pytest
import requests

from models import AuditLogModel, CustomerModel, InboxMessage, WhatsAppInboxReply, WhatsAppInboxEvent
from services import wa_replies
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_wa_inbox import setup, msg, post, PHONE, QUEUE, ROOT, CONTACT

USER_ID = "MX.13491208655302741918"
TOKEN = "fixture-outbound-secret-only"


@pytest.fixture
def channel(d1_env, setup, monkeypatch):
    (c, h), routes = setup
    creds = dict(routes[0], token=TOKEN, operators=[d1_env["u_a"]], consenting_peers=[PHONE, USER_ID])
    monkeypatch.setenv("WA_INBOX_GRAPH_VERSION", "v27.0")
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([creds]))
    monkeypatch.setenv("WA_INBOX_SEND", "true")
    calls = []

    def fake(url, **kwargs):
        assert url == "https://graph.facebook.com/v27.0/123456/messages"
        assert not kwargs["allow_redirects"] and kwargs["headers"]["Authorization"] == "Bearer "+TOKEN
        calls.append(kwargs["json"])
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"messages":[{"id":"wamid.out"}]}'
        return response

    monkeypatch.setattr(requests, "post", fake)

    def link(item):
        assert post(c, item).is_success
        event = c.get(QUEUE).json()["items"][0]
        r = c.post(f"{QUEUE}/{event['id']}/link", json=dict(CONTACT, contact_id=d1_env["cust_a_id"]), headers=h)
        assert r.is_success, r.text
        return r.json()["id"]

    return c, h, link, calls, creds


def urls(thread):
    return f"/api/inbox/threads/{thread}", f"{ROOT}/threads/{thread}"


def payload(c, view):
    p = c.get(view).json()
    return dict(reply_to=p["whatsapp"]["reply_to"], last_id=p["messages"][-1]["id"],
                body="Sí, tenemos lugar", confirm=True)


def test_disabled_restricted_and_expired(channel, d1_env, monkeypatch):
    c, h, link, calls, creds = channel
    view, api = urls(link(msg()))
    send = api+"/reply"
    body = payload(c, view)
    assert c.post(send, json=body).status_code == 403
    assert c.post(send, json=dict(body, confirm=False), headers=h).status_code == 403
    for extra in (dict(to="12345"), dict(recipient=PHONE), dict(tenant_id=1),
                  dict(body="  "), dict(confirm="true"), dict(body="a"*3001)):
        assert c.post(send, json={**body, **extra}, headers=h).status_code == 422
    other, oh = _login("ventas@clinicasur.mx")
    assert other.post(send, json=body, headers=oh).status_code == 403
    for env, value in (("WA_INBOX_SEND", "false"), ("WA_INBOX_SENDERS", "broken"),
                       ("WA_INBOX_SENDERS", json.dumps([dict(creds, operators=[])])),
                       ("WA_INBOX_SENDERS", json.dumps([dict(creds, phone_id="323456")])),
                       ("WA_INBOX_GRAPH_VERSION", "bad")):
        with monkeypatch.context() as ctx:
            ctx.setenv(env, value)
            assert c.get(view).json()["whatsapp"] is None
            assert c.post(send, json=body, headers=h).status_code == 403
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([dict(creds, consenting_peers=[])]))
    assert c.get(view).json()["whatsapp"]["reason"] == "not_allowed"
    assert c.post(send, json=body, headers=h).status_code == 409
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([creds]))
    with d1_env["SessionLocal"]() as db:
        event = db.query(WhatsAppInboxEvent).one()
        start = wa_replies.utc(event.created)
    monkeypatch.setattr(wa_replies, "now", lambda: start + timedelta(hours=24))
    assert c.get(view).json()["whatsapp"]["reason"] == "expired"
    assert c.post(send, json=body, headers=h).status_code == 409
    assert not calls


def test_replay_delivery_isolation_and_audit(channel, d1_env):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    with d1_env["SessionLocal"]() as db:
        db.get(CustomerModel, d1_env["cust_a_id"]).phone_primary = "5550000000"
        db.commit()
    body = payload(c, view)
    assert c.get(view).headers["cache-control"] == "no-store"
    result = c.post(api+"/reply", headers=h, json=body)
    assert result.json()["state"] == "accepted" and TOKEN not in result.text
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).status_code == 409
    assert len(calls) == 1
    sent = calls[0]
    assert sent["to"] == PHONE and "recipient" not in sent
    assert sent["context"]["message_id"] == "wamid.1" and sent["text"]["body"] == body["body"]
    assert not sent["text"]["preview_url"]
    trace = sent["biz_opaque_callback_data"]
    item = dict(id="wamid.out", recipient_id=PHONE, status="read")
    for bad in (dict(item, recipient_id="525550000000"), dict(item, id="unrelated"),
                dict(item, biz_opaque_callback_data=str(uuid4())), dict(item, recipient_type="group")):
        assert post(c, statuses=[bad]).is_success
    assert post(c, statuses=[item], secret="bad").status_code == 403
    assert post(c, statuses=[item], account="654322", phone="123457").is_success
    detail = c.get(view)
    assert trace not in detail.text and "wamid.out" not in detail.text and TOKEN not in detail.text
    assert detail.json()["messages"][-1]["delivery"] == "accepted"
    assert detail.json()["state"] == "pending"
    assert detail.json()["waiting_since"] and "response_seconds" not in detail.json()
    assert c.get("/api/inbox/threads").json()["items"][0]["delivery"] == "accepted"
    for status, expected in (("sent", "sent"), ("delivered", "delivered"), ("read", "read"),
                             ("delivered", "read"), ("failed", "read")):
        assert post(c, statuses=[dict(item, status=status)]).is_success
        data = c.get(view).json()
        assert data["state"] == "open" and len(data["messages"]) == 2
        assert data["messages"][-1]["delivery"] == expected
        assert "waiting_since" not in data and data["response_seconds"] >= 0
        assert data["messages"][-1]["source"] == "whatsapp_cloud"
    with d1_env["SessionLocal"]() as db:
        audit = db.query(AuditLogModel).filter_by(event_type="WA_INBOX_REPLY").one()
        assert "reserved" in audit.details_json and body["body"] not in audit.details_json
        assert db.query(WhatsAppInboxReply).count() == 1


def test_scoped_user_early_receipt_and_unreviewed_message(channel, monkeypatch):
    c, h, link, calls, _ = channel
    initial = msg(from_user_id=USER_ID)
    del initial["from"]
    view, api = urls(link(initial))
    assert c.get(view).json()["whatsapp"]["hint"].endswith(USER_ID[-6:])
    body = payload(c, view)
    second = dict(initial, id="wamid.2")
    assert post(c, second).is_success
    assert c.get(view).json()["whatsapp"]["reason"] == "changed"
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409
    link(second)
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409

    def early(url, **kwargs):
        sent = kwargs["json"]
        calls.append(sent)
        assert sent["recipient"] == USER_ID and "to" not in sent
        event = dict(id="wamid.early", recipient_user_id=USER_ID, status="delivered",
                     biz_opaque_callback_data=sent["biz_opaque_callback_data"])
        assert post(c, statuses=[event]).is_success
        raise requests.Timeout()

    monkeypatch.setattr(requests, "post", early)
    r = c.post(api+"/reply", headers=h, json=payload(c, view))
    assert r.json()["state"] == "delivered" and len(calls) == 1


@pytest.mark.parametrize("stop", ["manual", "BAJA", " stop! "])
def test_withdrawal_persists_across_new_inbound(channel, stop):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    body = payload(c, view)
    if stop == "manual":
        data = {k: v for k, v in body.items() if k != "body"}
        assert c.post(api+"/stop", json=data).status_code == 403
        assert c.post(api+"/stop", headers=h, json=data).is_success
    else:
        assert post(c, msg("stop", text={"body": stop})).is_success
    assert c.get(view).json()["whatsapp"]["reason"] == "blocked"
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409
    link(msg("later"))
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).status_code == 409
    assert not calls


@pytest.mark.parametrize("outcome", ["failed", "unknown"])
def test_ambiguous_result_no_retry_and_late_status(channel, monkeypatch, outcome):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    body = payload(c, view)

    def fake(url, **kwargs):
        calls.append(kwargs["json"])
        if outcome == "unknown":
            raise requests.Timeout()
        response = requests.Response()
        response.status_code = 400
        return response

    monkeypatch.setattr(requests, "post", fake)
    assert c.post(api+"/reply", headers=h, json=body).json()["state"] == outcome
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409
    assert len(calls) == 1
    assert c.get(view).json()["waiting_since"] and "response_seconds" not in c.get(view).json()
    link(msg("second"))
    if outcome == "unknown":
        receipt = dict(id="wamid.late", status="delivered", recipient_id=PHONE,
                       biz_opaque_callback_data=calls[0]["biz_opaque_callback_data"])
        assert post(c, statuses=[receipt]).is_success
        data = c.get(view).json()
        assert data["messages"][-2]["delivery"] == "delivered" and data["state"] == "pending"
    assert c.get(view).json()["whatsapp"]["reason"] is None


def test_manual_record_cannot_open_window_and_inactive_contact(channel, d1_env):
    c, h, link, calls, _ = channel
    assert post(c, msg(group_id="group")).is_success
    assert c.get(QUEUE).json()["items"] == []
    data = dict(kind="customer", contact_id=d1_env["cust_a_id"], channel="whatsapp",
                direction="incoming", body="Manual", request_key=str(uuid4()))
    view, api = urls(c.post("/api/inbox/messages", headers=h, json=data).json()["id"])
    assert c.get(view).json()["whatsapp"] is None
    assert c.post(api+"/reply", headers=h, json=dict(
        last_id=1, reply_to=1, body="hola", confirm=True)).status_code == 409
    link(msg())
    with d1_env["SessionLocal"]() as db:
        db.get(CustomerModel, data["contact_id"]).status = "INACTIVE"
        db.commit()
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).status_code == 409
    assert not calls


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_reply_confirmation_and_status(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=async(fn)=>{
            for(let n=0;n<160;n++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        const viewer={role:'SALES_AGENT',enabled_modules:['CORE','COMMERCE'],full_name:'Test'};
        currentUser=viewer;
        NuraI18n.currentLang='es';
        document.cookie='csrf_token=demo; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        const writes=[],check={},created=new Date().toISOString();
        let delivery=null,blocked=false;
        const person={kind:'customer',id:42,name:'Ana <b>Test</b>',state:'ACTIVE',phone:'5550001111'};
        const item={id:21,channel:'whatsapp',name:person.name,preview:'Hola',state:'pending',updated:created};
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST'){
                writes.push({url,body:JSON.parse(opts.body)});
                if(url.endsWith('/reply'))delivery='accepted';
                if(url.endsWith('/stop'))blocked=true;
                return Response.json({id:21,state:delivery});
            }
            if(url.endsWith('/templates'))return Response.json({items:[],business:'Test'});
            if(url.endsWith('/threads/21')){
                const messages=[{id:13,body:'Hola <b>test</b>',author:'Ana',created,direction:'incoming',source:'whatsapp_cloud'}];
                if(delivery) messages.push({id:14,body:'OK',author:'Test',created,direction:'outgoing',delivery,source:'whatsapp_cloud'});
                return Response.json({...item,messages,person,whatsapp:{
                    reply_to:13,until:created,hint:'ID …123456',reason:blocked?'blocked':delivery?'attempted':null}});
            }
            return Response.json({items:[item]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait(()=>get('button[data-thread]'));
        click('button[data-thread]');
        await wait(()=>get('#ib-wa-reply'));
        const manual=get('.ib-manual');
        check.separation=!!manual && !manual.open && !get('#ib-body').getClientRects().length &&
            get('#ib-wa-reply').getClientRects().length>0 && get('.ib-log').clientHeight>200;
        if(innerWidth<850) check.compact=!get('.ib-head').getClientRects().length;
        click('.ib-manual summary');
        const note=get('#ib-body');
        note.value='Nota privada';
        note.dispatchEvent(new Event('input'));
        click('#ib-wa-reply');
        check.private=!get('#ib-wa-text').value && !get('#ib-dialog b') && get('#ib-dialog').textContent.includes('123456');
        get('#ib-wa-text').value='Cancelar';
        click('#ib-wa-preview');
        click('#ib-close');
        check.cancel=!writes.length && !get('#ib-dialog').open;
        click('#ib-wa-reply');
        const body='Hola <em>Test</em> '+'x'.repeat(200);
        get('#ib-wa-text').value=body;
        click('#ib-wa-preview');
        click('#ib-wa-edit');
        check.edit=get('#ib-wa-text').value===body && !writes.length;
        click('#ib-wa-preview');
        check.safe=!get('#ib-dialog em') && get('#ib-dialog').scrollWidth<=get('#ib-dialog').clientWidth+1;
        click('#ib-wa-submit');
        click('#ib-wa-submit');
        await wait(()=>get('.ib-log')?.textContent.includes('Aceptado por Meta'));
        check.once=writes.length===1 && writes[0].url==='/api/inbox/whatsapp/threads/21/reply' &&
            writes[0].body.confirm===true && writes[0].body.body===body && writes[0].body.reply_to===13 &&
            !writes[0].body.to && !get('#ib-wa-reply') && get('#ib-body').value==='Nota privada';
        delivery='delivered';
        click('#ib-wa-sync');
        await wait(()=>get('.ib-log')?.textContent.includes('Entregado'));
        check.status=!get('.ib-log').textContent.includes('Enviado fuera') && writes.length===1;
        click('.ib-more summary');
        check.menu=get('#ib-wa-stop').getClientRects().length>0;
        click('#ib-wa-stop');
        click('#ib-wa-submit');
        await wait(()=>get('#ib-wa-actions')?.textContent.includes('Baja registrada'));
        check.stop=writes.length===2 && writes[1].url.endsWith('/stop') && !writes[1].body.body && !get('#ib-wa-reply');
        check.fit=get('.ib-frame').scrollWidth<=get('.ib-frame').clientWidth+1 && get('.ib-log').clientHeight>0;
        Inbox.configure(null);
        check.logout=!get('#tab-inbox').textContent;
        return check;
    })()""",viewport_width=width)
    assert result and all(result.values()), result


@pytest.mark.parametrize("stop_by_id", [True, False])
def test_audit_opt_out_delivered_with_one_identifier(channel, stop_by_id):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg(from_user_id=USER_ID)))
    no_phone = msg("wamid.only-id", from_user_id=USER_ID)
    del no_phone["from"]
    only_phone = msg("wamid.only-phone")
    stop, followup = (no_phone, only_phone) if stop_by_id else (only_phone, no_phone)
    stop["text"] = {"body": "BAJA"}
    link(stop)
    link(followup)
    detail = c.get(view).json()
    assert detail["whatsapp"]["reason"] == "blocked"
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).status_code == 409
    assert not calls


def test_audit_same_sender_on_two_contacts(channel):
    c, h, link, calls, _ = channel
    first, _ = urls(link(msg()))
    lead = c.post("/api/leads", headers=h, json=dict(first_name="Test", last_name="Dos",
                                                    phone_primary="55 9000 1134")).json()
    assert post(c, msg("wamid.shared")).is_success
    event = c.get(QUEUE).json()["items"][0]
    saved = c.post(f"{QUEUE}/{event['id']}/link", headers=h, json=dict(
        kind="lead", contact_id=lead["id"], code=lead["lead_number"], confirm=True))
    second, api = urls(saved.json()["id"])
    assert first != second
    assert c.get(second).json()["whatsapp"]["reason"] == "ambiguous"
    assert c.post(api+"/reply", headers=h, json=payload(c, second)).status_code == 409
    assert not calls


def test_audit_review_newest_first(channel):
    c, h, link, calls, _ = channel
    older, newer = msg("wamid.old"), msg("wamid.new")
    older["timestamp"] = str(int(newer["timestamp"])-120)
    assert post(c, older, newer).is_success
    view, api = urls(link(newer))
    assert c.get(view).json()["whatsapp"]["reason"] == "changed"
    link(older)
    assert c.get(view).json()["whatsapp"]["reason"] is None
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).is_success
    assert len(calls) == 1 and calls[0]["context"]["message_id"] == newer["id"]


def test_audit_provider_reusing_delivery_id(channel):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).json()["state"] == "accepted"
    link(msg("wamid.2"))
    body = payload(c, view)
    # The simulated provider returns the same delivery ID for two different submissions.
    second = c.post(api+"/reply", headers=h, json=body)
    assert second.json()["state"] == "unknown"
    assert c.post(api+"/reply", headers=h, json=body).status_code == 409
    assert len(calls) == 2
    assert post(c, statuses=[dict(id="wamid.out", status="read", recipient_id=PHONE)]).is_success
    thread = c.get(view).json()
    assert [m["delivery"] for m in thread["messages"] if m["delivery"]] == ["read", "unknown"]
    assert thread["state"] == "pending"


def test_audit_unreviewed_message_with_only_one_identifier(channel):
    c, h, link, calls, _ = channel
    link(msg(from_user_id=USER_ID))
    no_phone = msg("wamid.scoped", from_user_id=USER_ID)
    del no_phone["from"]
    view, api = urls(link(no_phone))
    assert c.get(view).json()["whatsapp"]["reason"] is None
    assert post(c, msg("wamid.other-tenant"), account="654322", phone="123457").is_success
    assert c.get(view).json()["whatsapp"]["reason"] is None
    assert post(c, msg("wamid.phone-only")).is_success
    assert c.get(view).json()["whatsapp"]["reason"] == "changed"
    assert c.post(api+"/reply", headers=h, json=payload(c, view)).status_code == 409
    assert not calls


@pytest.fixture
def controlled_pilot(channel, setup, monkeypatch):
    _, routes = setup
    row = dict(routes[0], test_senders=[PHONE, "14155550123"], reply_operator="ventas@tallernorte.mx",
               reply_to=[PHONE, "14155550123"])
    monkeypatch.setattr("services.wa_webhook.is_production", lambda: True)
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([row]))
    monkeypatch.setenv("WA_INBOX_REPLY_TOKEN", TOKEN)
    return row


def test_pilot_exact_scope_and_receive_only_fallback(channel, controlled_pilot, monkeypatch):
    c, h, link, calls, _ = channel
    row = controlled_pilot
    other = row["test_senders"][1]
    for extra in [dict(test_from=PHONE), dict(test_senders=[]), dict(test_senders=[PHONE, PHONE]),
                  dict(test_senders=[PHONE, other, "14155550124"]), dict(test_senders=PHONE),
                  dict(test_senders=[PHONE, "*"]), dict(reply_to=["14155550124"]),
                  dict(reply_to="*"), dict(reply_operator="*"), dict(reply_operator=["any"])]:
        with monkeypatch.context() as ctx:
            ctx.setenv("WA_INBOX_BINDINGS", json.dumps([dict(row, **extra)]))
            assert post(c, msg()).status_code == 404
    for key in ("WA_PILOT_ENABLED", "WA_PILOT_SEND", "WA_INBOX_REMINDERS"):
        with monkeypatch.context() as ctx:
            ctx.setenv(key, "true")
            assert post(c, msg()).status_code == 404
    assert post(c, msg("malformed", **{"from": [other]}), msg("hidden", **{"from": None}, from_user_id=USER_ID),
                msg("unlisted", **{"from": "1" + PHONE[1:]}), msg("group", group_id="abc")).is_success
    assert c.get(QUEUE).json()["items"] == []
    view, api = urls(link(msg()))
    body = payload(c, view)
    for key, value in [("WA_INBOX_SEND", "false"), ("WA_INBOX_REPLY_TOKEN", ""),
                       ("WA_INBOX_BINDINGS", json.dumps([dict(row, reply_operator="different@example.org")]))]:
        with monkeypatch.context() as ctx:
            ctx.setenv(key, value)
            assert c.get(QUEUE).json()["enabled"]
            assert c.get(view).json()["whatsapp"] is None
            assert c.post(api+"/reply", json=body, headers=h).status_code == 403
    with monkeypatch.context() as ctx:
        ctx.setenv("WA_INBOX_BINDINGS", json.dumps([dict(row, reply_to=[other])]))
        assert c.get(view).json()["whatsapp"]["reason"] == "not_allowed"
        assert c.post(api+"/reply", json=body, headers=h).status_code == 409
    assert post(c, msg("next", **{"from": other})).is_success
    assert [x["phone"] for x in c.get(QUEUE).json()["items"]] == [other]
    assert not calls


def test_pilot_operator_confirmed_source_and_status(channel, controlled_pilot):
    c, h, link, calls, _ = channel
    other = controlled_pilot["test_senders"][1]
    view, api = urls(link(msg("second", from_user_id=USER_ID, **{"from": other})))
    state = c.get(view).json()["whatsapp"]
    assert state["hint"].endswith(other[-4:]) and not state["reason"] and not state["reminders"]
    data = payload(c, view)
    assert c.post(api+"/reply", json=dict(data, to=PHONE), headers=h).status_code == 422
    assert c.post(api+"/reply", json=dict(data, confirm=False), headers=h).status_code == 403
    assert not calls
    assert c.post(api+"/reply", json=data, headers=h).json()["state"] == "accepted"
    assert c.post(api+"/reply", json=data, headers=h).status_code == 409
    assert len(calls) == 1 and calls[0]["to"] == other and "recipient" not in calls[0]
    assert calls[0]["context"] == {"message_id": "second"}
    status = dict(id="wamid.out", status="delivered", recipient_id=other)
    for change in ({"recipient_id": PHONE}, {"recipient_id": "14155550124"}, {"recipient_user_id": "wrong"}):
        assert post(c, statuses=[dict(status, **change)]).is_success
        assert c.get(view).json()["messages"][-1]["delivery"] == "accepted"
    assert post(c, statuses=[status]).is_success
    assert c.get(view).json()["messages"][-1]["delivery"] == "delivered"


def test_two_pilot_senders_same_thread_blocks_reply(channel, controlled_pilot):
    c, h, link, calls, _ = channel
    thread = link(msg())
    other = controlled_pilot["test_senders"][1]
    assert thread == link(msg("second", **{"from": other}))
    view, api = urls(thread)
    assert c.get(view).json()["whatsapp"]["reason"] == "ambiguous"
    assert c.post(api+"/reply", json=payload(c, view), headers=h).status_code == 409
    assert not calls
