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
        await new Promise(done=>setTimeout(done,150));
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

def test_chat_can_continue_delivered_and_accepted_without_extending_window(channel, controlled_pilot,
                                                                           d1_env, monkeypatch):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    url = api + "/reply"
    wa = c.get(view).json()["whatsapp"]
    assert wa["chat"] is True
    # A reply from the old, one-at-a-time client already exists at rollout.
    legacy = payload(c, view)
    assert c.post(url, json=legacy, headers=h).json()["state"] == "accepted"
    assert post(c, statuses=[dict(id="wamid.out", recipient_id=PHONE, status="delivered")]).is_success
    detail = c.get(view).json()
    assert detail["state"] == "open" and detail["whatsapp"]["reason"] is None
    assert c.post(url, json=dict(payload(c, view), body="legacy retry"), headers=h).status_code == 409

    def provider(cfg, data):
        calls.append(data)
        return "accepted", "wamid.out." + str(len(calls)), None
    monkeypatch.setattr(wa_replies, "submit", provider)
    for text in ["Sí, claro", "Nos vemos mañana", "Nos vemos mañana"]:
        draft = dict(payload(c, view), body=text, chat=True)
        assert c.post(url, json=draft, headers=h).json()["state"] == "accepted"
        assert c.post(url, json=draft, headers=h).status_code == 409
        assert calls[-1]["to"] == PHONE and calls[-1]["text"]["body"] == text
        assert "context" not in calls[-1]
        assert c.get(view).json()["whatsapp"]["until"] == wa["until"]
    assert len(calls) == len({s["biz_opaque_callback_data"] for s in calls}) == 4
    with d1_env["SessionLocal"]() as db:
        rows = db.query(WhatsAppInboxReply).order_by(WhatsAppInboxReply.id).all()
        assert rows[0].after_message_id is None and len({r.after_message_id for r in rows}) == 4
        start = wa_replies.utc(db.query(WhatsAppInboxEvent).one().created)
    for index, state in [(4,"read"), (2,"failed"), (3,"delivered")]:
        assert post(c, statuses=[dict(id="wamid.out."+str(index), status=state, recipient_id=PHONE)]).is_success
    detail = c.get(view).json()
    assert detail["state"] == "open"
    assert [m["delivery"] for m in detail["messages"][1:]] == ["delivered","failed","delivered","read"]
    monkeypatch.setattr(wa_replies, "now", lambda: start + timedelta(hours=24))
    assert c.get(view).json()["whatsapp"]["reason"] == "expired"
    assert c.post(url, json=dict(payload(c, view), chat=True), headers=h).status_code == 409
    assert len(calls) == 4


def test_chat_no_automatic_retry_and_stop_between_sends(channel, controlled_pilot, monkeypatch):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    def provider(cfg, data):
        calls.append(data)
        return "unknown", None, None
    monkeypatch.setattr(wa_replies, "submit", provider)
    draft = lambda: dict(payload(c, view), chat=True)
    assert c.post(api+"/reply", json=dict(draft(), confirm=False), headers=h).status_code == 403
    assert c.post(api+"/reply", json=dict(draft(), to=PHONE), headers=h).status_code == 422
    assert c.post(api+"/reply", json=draft(), headers=h).json()["state"] == "unknown"
    assert c.get(view).json()["whatsapp"]["reason"] == "unconfirmed"
    assert c.post(api+"/reply", json=draft(), headers=h).status_code == 409
    assert post(c, statuses=[dict(id="late", status="sent", recipient_id=PHONE,
                                   biz_opaque_callback_data=calls[0]["biz_opaque_callback_data"])]).is_success
    assert c.get(view).json()["whatsapp"]["reason"] is None
    pending = draft()
    assert post(c, msg("stop",text={"body":"BAJA"})).is_success
    assert c.post(api+"/reply", json=pending, headers=h).status_code == 409
    assert c.get(view).json()["whatsapp"]["reason"] == "blocked"
    assert len(calls) == 1


def test_chat_cannot_bypass_operator_or_pending_review(channel, controlled_pilot, monkeypatch):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    draft = dict(payload(c, view), chat=True)
    with monkeypatch.context() as ctx:
        ctx.setenv("WA_INBOX_BINDINGS", json.dumps([dict(controlled_pilot, reply_operator="other@example.org")]))
        assert c.post(api+"/reply", json=draft, headers=h).status_code == 403
    assert post(c, msg("pending")).is_success
    assert c.post(api+"/reply", json=draft, headers=h).status_code == 409
    assert not calls


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_chat_continuous_sends_and_private_drafts(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=async fn=>{
            for(let i=0;i<170;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        await new Promise(done=>setTimeout(done,150));
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],full_name:'Test'};
        NuraI18n.currentLang='es';
        document.cookie='csrf_token=demo; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        const writes=[],check={},created=new Date().toISOString();
        const person={kind:'customer',id:42,name:'Ana Test',state:'ACTIVE',phone:'5550001111'};
        const item={id:21,channel:'whatsapp',name:person.name,preview:'Hola',state:'open',updated:created};
        const messages=[{id:13,body:'Hola',author:'Ana',created,direction:'incoming',source:'whatsapp_cloud'},
           {id:14,body:'Hola!',author:'Test',created,direction:'outgoing',delivery:'delivered',source:'whatsapp_cloud'}];
        let reason=null,release;
        const base='/api/inbox/whatsapp/pending',m={id:31,phone:'14155551111',created,body:'Nuevo'};
        window.fetch=async(url,opts={})=>{
            if(url===base+'?summary=true')return Response.json({enabled:true,grouped:true,count:1});
            if(url===base)return Response.json({enabled:true,grouped:true,items:[m]});
            if(url===base+'/31/chat')return Response.json({messages:[{...m,direction:'incoming'}],phone:m.phone,event_ids:[31],last_reply:0});
            if(url==='/api/directory/customer/42')return Response.json({...person,code:'CUST-42',activity:[],sales:[],quotes:[]});
            if(opts.method==='POST'){
                const data=JSON.parse(opts.body);
                writes.push({url,data});
                if(writes.length===1)await new Promise(done=>release=done);
                messages.push({id:14+writes.length,body:data.body,author:'Test',created,
                    direction:'outgoing',delivery:'accepted',source:'whatsapp_cloud'});
                return Response.json({id:21,state:'accepted'});
            }
            if(url.endsWith('/templates'))return Response.json({items:[],business:'Test'});
            if(url.endsWith('/threads/21'))return Response.json({...item,messages,person,whatsapp:{
                chat:true,reply_to:13,until:new Date(Date.now()+3600000).toISOString(),hint:'•••• 1111',reason,review_id:reason==='changed'?31:null}});
            return Response.json({items:[item]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait(()=>get('button[data-thread]'));
        click('button[data-thread]');
        await wait(()=>get('#ib-wa-send'));
        check.menu=!get('#ib-toggle').getClientRects().length && !!get('#ib-plus').getClientRects().length;
        click('#ib-plus');
        check.tools=get('#ib-tools').open && get('#ib-book').getClientRects().length>0 && !!get('#ib-follow');
        click('#ib-follow');
        check.follow=get('#csf-activity-type').value==='CALL' && get('#csf-name').textContent===person.name;
        closeCalendarScheduleModal();
        click('#ib-contact');
        await wait(()=>get('#ib-facts')?.textContent.includes('Saldo pendiente'));
        check.profile=get('#ib-dialog').open && get('#ib-facts').textContent.includes('Compras');
        click('#ib-close');
        const input=get('#ib-wa-text'),button=get('#ib-wa-send'),log=get('.ib-log');
        const type=(el,text)=>{el.value=text;el.dispatchEvent(new Event('input'));};
        check.visible=input.getClientRects().length>0 && !get('.ib-manual').open && button.disabled &&
            get('.ib-frame').scrollWidth<=get('.ib-frame').clientWidth+1 && log.clientHeight>200;
        click('#ib-plus');click('#ib-note');
        type(get('#ib-body'),'Nota privada');
        click('.ib-manual summary');
        check.separate=!input.value && button.disabled && !get('#ib-body').getClientRects().length;
        input.focus();type(input,'   ');button.click();
        check.blank=!writes.length;
        type(input,'Segunda <b>prueba</b>');
        button.click();button.click();
        await wait(()=>release);
        check.direct=writes.length===1 && !get('#ib-dialog').open && !input.value && button.disabled;
        type(input,'Tercera');button.click();
        check.busy=writes.length===1 && log.querySelector('.ib-sending') && !log.querySelector('b');
        release();
        await wait(()=>!button.disabled);
        check.focus=document.activeElement===input && input.value==='Tercera' && input===get('#ib-wa-text');
        button.click();
        await wait(()=>log.querySelectorAll('article').length===4 && !log.querySelector('.ib-sending'));
        check.twice=writes.length===2 && writes.every((w,i)=>w.url==='/api/inbox/whatsapp/threads/21/reply'
           && w.data.confirm===true && w.data.chat===true && w.data.reply_to===13 && w.data.last_id===14+i
           && w.data.body===['Segunda <b>prueba</b>','Tercera'][i] && !w.data.to);
        check.safe=!log.querySelector('b') && !log.textContent.includes('Nota privada') &&
           get('#ib-body').value==='Nota privada' && !input.value && input.isConnected;
        type(input,'Un borrador');
        click('#ib-wa-sync');
        await wait(()=>input!==get('#ib-wa-text'));
        check.draft=get('#ib-wa-text').value==='Un borrador' && get('#ib-body').value==='Nota privada';
        reason='expired';click('#ib-wa-sync');
        await wait(()=>get('#ib-wa-text')?.disabled && get('#ib-wa-send')?.disabled);
        check.expired=get('#ib-wa-actions').textContent.includes('24 h') && writes.length===2;
        reason='changed';click('#ib-wa-sync');
        await wait(()=>get('#ib-wa-review-chat'));
        click('#ib-wa-review-chat');
        await wait(()=>get('#ib-pending-text')&&!get('#ib-pending-text').disabled);
        click('#ib-private-plus');
        check.review=get('#ib-pending-link').textContent.includes(person.name) && writes.length===2;
        click('#ib-pending-link');
        check.link=get('#ib-dialog').textContent.includes('CUST-42') && writes.length===2;
        click('#ib-close');
        click('#ib-back');click('#ib-private');
        check.filter=!!get('[data-private]') && !get('button[data-thread]');
        click('#ib-all');await wait(()=>get('button[data-thread]'));
        check.inbox=!!get('[data-private]') && !!get('button[data-thread]');
        Inbox.configure(null);
        check.logout=!get('#tab-inbox').textContent;
        return check;
    })()""",viewport_width=width)
    assert result and all(result.values()), result


def test_private_chat_and_link(channel, controlled_pilot, d1_env, monkeypatch):
    from models import WhatsAppPendingReply, InboxThread
    c, h, _, calls, _ = channel
    other = controlled_pilot["test_senders"][1]
    with d1_env["SessionLocal"]() as db:
        before = db.query(CustomerModel).count()
    def provider(cfg, data):
        calls.append(data)
        return "accepted", "out." + str(len(calls)), None
    monkeypatch.setattr(wa_replies, "submit", provider)
    assert post(c, msg("1", **{"from":other}), msg("2", **{"from":other}), msg("3")).is_success
    groups = c.get(QUEUE).json()
    assert groups["grouped"] and len(groups["items"]) == 2
    assert c.get(QUEUE+"?summary=true").json()["count"] == 2
    eid = next(m["id"] for m in groups["items"] if m["phone"] == other)
    path = QUEUE + "/" + str(eid)
    def chat():
        r = c.get(path+"/chat")
        assert r.is_success, r.text
        return r.json()
    def history():
        detail = chat()
        return {k: detail[k] for k in ("event_ids", "last_reply")}
    assert len(chat()["messages"]) == 2 and not chat()["reason"]
    for text in ["Hola", "¿Con quién tengo el gusto?"]:
        data = dict(confirm=True, history=history(), body=text)
        assert c.post(path+"/reply", headers=h, json=dict(data, to=other)).status_code == 422
        assert c.post(path+"/reply", headers=h, json=data).json()["state"] == "accepted"
        assert c.post(path+"/reply", headers=h, json=data).status_code == 409
    assert len(calls) == 2 and all(x["to"] == other for x in calls)
    rows = c.get(QUEUE).json()["items"]
    preview = next(x for x in rows if x["id"] == eid)
    assert preview["preview"] == "¿Con quién tengo el gusto?" and preview["answered"]
    assert "preview" not in next(x for x in rows if x["id"] != eid)
    receipt = dict(id="out.2", status="delivered", recipient_id=other)
    assert post(c, statuses=[dict(receipt, recipient_id=PHONE)]).is_success
    assert chat()["messages"][-1]["delivery"] == "accepted"
    assert post(c, statuses=[receipt]).is_success
    assert chat()["messages"][-1]["delivery"] == "delivered"
    assert not c.get("/api/inbox/threads").json()["items"]
    with d1_env["SessionLocal"]() as db:
        assert db.query(CustomerModel).count() == before and not db.query(InboxThread).first()
        assert db.query(WhatsAppPendingReply).count() == 2
    customer = dict(first_name="Ana",last_name="Luna",confirm=True,remember=True,history=history())
    assert post(c, msg("4",text={"body":"Ana Luna"}, **{"from":other})).is_success
    assert c.post(path+"/customer",headers=h,json=customer).status_code == 409
    customer["history"] = history()
    linked = c.post(path+"/customer",headers=h,json=customer)
    assert linked.is_success, linked.text
    assert c.get(path+"/chat").status_code == 404
    assert c.post(path+"/reply", headers=h, json=data).status_code == 404
    view, api = urls(linked.json()["id"])
    assert post(c, statuses=[dict(receipt, status="read")]).is_success
    detail = c.get(view).json()
    assert len(detail["messages"]) == 5 and detail["remembered"]
    assert next(m for m in detail["messages"] if m["body"]=="¿Con quién tengo el gusto?")["delivery"]=="read"
    assert c.get(QUEUE+"?summary=true").json()["count"] == 1
    with d1_env["SessionLocal"]() as db:
        assert db.query(CustomerModel).count() == before+1 and not db.query(WhatsAppPendingReply).first()
    assert not detail["whatsapp"]["reason"]
    assert c.post(api+"/reply",json=dict(payload(c,view),chat=True),headers=h).is_success


def test_private_chat_expires_and_respects_withdrawal(channel, controlled_pilot, monkeypatch):
    c,h,_,calls,_ = channel
    assert post(c,msg("start")).is_success
    eid=c.get(QUEUE).json()["items"][0]["id"]
    path=QUEUE+"/"+str(eid)
    history=dict(event_ids=[eid],last_reply=0)
    data=dict(history=history,body="Hola",confirm=True)
    with monkeypatch.context() as ctx:
        ctx.setenv("WA_INBOX_SEND","false")
        assert c.post(path+"/reply",json=data,headers=h).status_code == 403
    with monkeypatch.context() as ctx:
        future=wa_replies.now()+timedelta(hours=24)
        ctx.setattr(wa_replies,"now",lambda: future)
        assert c.get(path+"/chat").json()["reason"]=="expired"
        assert c.post(path+"/reply",json=data,headers=h).status_code == 409
    assert c.post(path+"/stop",headers=h,json={"confirm":True}).is_success
    assert c.get(path+"/chat").json()["reason"]=="blocked"
    assert c.post(path+"/reply",json=data,headers=h).status_code == 409
    assert not calls


@pytest.mark.parametrize("width", [390,1280])
def test_browser_pending_chat_no_customer_until_confirmation(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=async fn=>{
            for(let i=0;i<170;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        await new Promise(done=>setTimeout(done,150));
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE'],full_name:'Test'};
        NuraI18n.currentLang='es';
        document.cookie='csrf_token=demo; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        const base='/api/inbox/whatsapp/pending',writes=[],checks={};
        const m={id:10,phone:'14155550123',created:new Date().toISOString(),body:'Hola <b>prueba</b>'};
        const messages=[{...m,direction:'incoming'}];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST'){
                const data=JSON.parse(opts.body);
                writes.push({url,data});
                messages.push({body:data.body,created:m.created,direction:'outgoing',delivery:'delivered'});
                return Response.json({state:'accepted'});
            }
            if(url===base+'?summary=true')return Response.json({enabled:true,count:1});
            if(url===base)return Response.json({enabled:true,grouped:true,items:[m]});
            if(url===base+'/10/chat')return Response.json({messages,phone:m.phone,event_ids:[10],last_reply:writes.length});
            return Response.json({items:[]});
        };
        applyShellMode(false,currentUser); switchTab('inbox');
        await wait(()=>get('#ib-wa-review')?.textContent.includes('(1)'));
        click('#ib-wa-review');await wait(()=>get('.ib-wa-source'));click('.ib-wa-source');
        await wait(()=>get('#ib-wa-request')&&!get('#ib-wa-request').disabled);
        const modal=get('#ib-dialog');
        checks.pending=modal.textContent.includes('Sin registrar')&&!modal.querySelector('b');
        click('#ib-private-plus');click('#ib-wa-request');
        checks.draft=get('#ib-pending-text').value.includes('nombre')&&!writes.length;
        checks.fit=modal.scrollWidth<=modal.clientWidth+1;
        click('#ib-pending-send');click('#ib-pending-send');
        await wait(()=>modal.textContent.includes('Entregado'));
        const input=get('#ib-pending-text');
        input.value='Gracias';input.dispatchEvent(new Event('input'));click('#ib-pending-send');
        await wait(()=>modal.querySelectorAll('article').length===3);
        checks.two=writes.length===2&&writes.every((w,i)=>w.url===base+'/10/reply'&&
            w.data.history.last_reply===i&&!w.data.phone&&!w.data.to);
        checks.stillPending=modal.textContent.includes('Sin registrar');
        click('#ib-private-plus');click('.ib-wa-new');
        checks.confirm=!!get('#ib-wa-create-form')&&modal.textContent.includes('conversación completa')&&writes.length===2;
        Inbox.configure(null);
        return checks;
    })()""", viewport_width=width)
    assert result and all(result.values()), result


def test_private_review_from_linked_pilot_never_publishes_on_open(channel, controlled_pilot, d1_env):
    c, h, link, calls, _ = channel
    view, api = urls(link(msg("known")))
    assert post(c, msg("unreviewed", text={"body":"Private question"}),
                msg("other", **{"from": controlled_pilot["test_senders"][1]})).is_success
    detail = c.get(view)
    wa = detail.json()["whatsapp"]
    assert wa["reason"] == "changed" and "Private question" not in detail.text
    path = QUEUE + "/" + str(wa["review_id"])
    private = c.get(path+"/chat").json()
    assert private["phone"] == PHONE and private["messages"][0]["body"] == "Private question"
    assert c.post(api+"/reply", headers=h, json=dict(payload(c, view),chat=True)).status_code == 409
    assert not calls and c.get(QUEUE+"?summary=true").json()["count"] == 2
    confirm = dict(CONTACT, contact_id=d1_env["cust_a_id"],
                   history={k:private[k] for k in ("event_ids","last_reply")})
    assert c.post(path+"/link", headers=h, json=confirm).is_success
    detail = c.get(view).json()
    assert detail["whatsapp"]["reason"] is None and "review_id" not in detail["whatsapp"]
    assert len(detail["messages"]) == 2 and not calls
    assert c.post(api+"/reply", headers=h, json=dict(payload(c, view),chat=True)).is_success
    assert len(calls)==1 and calls[0]["to"] == PHONE


def test_live_pilot_scope_and_committed_changes(channel, controlled_pilot, monkeypatch):
    c, h, link, calls, _ = channel
    changes = ROOT + "/changes"

    def cursor():
        return c.get(QUEUE + "?summary=true").json()["cursor"]

    initial = cursor()
    assert c.get(changes, params={"after": "bad"}).status_code == 422
    assert post(c, msg("bad"), secret="invalid").status_code == 403
    assert post(c, msg("other", **{"from": "14155550124"})).is_success
    assert cursor() == initial
    view, api = urls(link(msg("first")))
    linked = cursor()
    assert linked != initial
    assert post(c, msg("first")).is_success and cursor() == linked
    assert c.post(api + "/reply", json=payload(c, view), headers=h).is_success
    status = dict(id="wamid.out", status="delivered", recipient_id=PHONE)
    assert post(c, statuses=[dict(status, recipient_id="14155550123")]).is_success
    assert cursor() == linked
    assert post(c, statuses=[status]).is_success
    delivered = cursor()
    assert delivered != linked
    result = c.get(changes, params={"after": linked})
    assert result.json() == {"cursor": delivered} and result.headers["cache-control"] == "no-store"
    assert post(c, statuses=[status]).is_success and cursor() == delivered
    assert post(c, msg("second", **{"from": "14155550123"})).is_success
    assert cursor() != delivered and len(calls) == 1
    summary = c.get(QUEUE + "?summary=true").json()
    assert len(summary["latest_ids"]) == summary["count"] == 1
    assert summary["latest_ids"] == [c.get(QUEUE).json()["items"][0]["id"]]
    other, _ = _login("ventas@clinicasur.mx")
    assert other.get(changes, params={"after": linked}).status_code == 403
    monkeypatch.setenv("WA_INBOX_SEND", "false")
    assert c.get(changes, params={"after": linked}).status_code == 403
    assert "cursor" not in c.get(QUEUE + "?summary=true").json()
    assert "latest_ids" not in c.get(QUEUE + "?summary=true").json()


@pytest.mark.parametrize("width", [390, 1280])
def test_live_whatsapp_inbox_without_manual_refresh(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s);
        const wait=async fn=>{
            for(let i=0;i<160;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        await new Promise(r=>setTimeout(r,150));
        currentUser={id:3,tenant_id:8,role:'OWNER_ADMIN',enabled_modules:['CORE'],full_name:'Test'};
        NuraI18n.currentLang='es';
        document.cookie='csrf_token=demo; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        const person={kind:'customer',id:42,name:'Ana Test',state:'ACTIVE'};
        const created=new Date().toISOString(),base='/api/inbox/whatsapp/pending';
        const item={id:21,channel:'whatsapp',name:person.name,preview:'Hola',state:'open',updated:created};
        const m={id:31,phone:'14155551111',created,body:'Nuevo',direction:'incoming'};
        const pending=[m],messages=[{...m,id:13,source:'whatsapp_cloud'}];
        const writes=[],checks={};
        let release,signal,version=0;
        const cursor=()=>String(version).padStart(32,'0');
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST')writes.push(url);
            if(url===base+'?summary=true')return Response.json({enabled:true,grouped:true,count:1,cursor:cursor(),latest_ids:[pending.at(-1).id]});
            if(url===base)return Response.json({enabled:true,grouped:true,items:[m]});
            if(url===base+'/31/chat')return Response.json({messages:pending,phone:m.phone,event_ids:pending.map(x=>x.id),last_reply:0});
            if(url==='/api/inbox/whatsapp/changes?after='+cursor()){
                signal=opts.signal;
                return new Promise(done=>release=()=>{
                    version++;release=null;done(Response.json({cursor:cursor()}));
                });
            }
            if(url.includes('/summary'))return Response.json({user_id:3,tenant_id:8,unread:0});
            if(url.endsWith('/team'))return Response.json({user_id:3,items:[]});
            if(url.endsWith('/templates'))return Response.json({items:[{name:'Correo',channel:'email',body:'NO'},
                {name:'Saludo',channel:'both',body:'Hola {{cliente}} de {{negocio}}'}],business:'Test'});
            if(url.endsWith('/threads/21'))return Response.json({...item,messages,person,whatsapp:{
                chat:true,reply_to:messages.at(-1).id,until:created,hint:'1111'}});
            return Response.json({items:[item]});
        };
        applyShellMode(false,currentUser);switchTab('inbox');
        await wait(()=>release && get('[data-thread]'));
        get('button[data-thread]').click();
        await wait(()=>get('#ib-wa-text'));
        const input=get('#ib-wa-text');
        checks.badge=get('#ib-count').textContent==='1' && get('#ib-sound').getAttribute('aria-pressed')==='false';
        get('#ib-plus').click();get('#ib-quick').click();
        await wait(()=>get('#ib-quick-dialog select'));
        checks.filter=get('#ib-pattern').options.length===1;
        get('#ib-quick-close').click();
        await wait(()=>!get('#ib-quick-dialog'));
        input.focus();
        document.execCommand('insertText',false,'/');
        await wait(()=>get('#ib-quick-dialog select'));
        checks.slash=input.value==='';
        get('#ib-fields').requestSubmit();
        await wait(()=>!get('#ib-quick-dialog'));
        checks.quick=input.value==='Hola Ana Test de Test' && !writes.length;
        input.focus();input.value='Borrador';input.dispatchEvent(new Event('input'));
        messages.push({...messages[0],id:14,body:'Llegó <em>nuevo</em>'});
        release();
        await wait(()=>get('[data-message="14"]'));
        checks.linked=document.activeElement===input && input.value==='Borrador' && !get('.ib-log em');
        get('#ib-back').click();
        await wait(()=>get('[data-private]') && release);
        get('[data-private]').click();
        await wait(()=>get('#ib-pending-text') && !get('#ib-pending-text').disabled);
        const draft=get('#ib-pending-text');
        checks.read=get('#ib-count').hidden;
        get('#ib-private-plus').click();get('#ib-private-quick').click();
        await wait(()=>get('#ib-quick-dialog select'));
        const name=get('#ib-fields input[name=cliente]');
        checks.noLeak=name.value==='';
        name.value='Sol';name.dispatchEvent(new Event('input',{bubbles:true}));
        get('#ib-fields').requestSubmit();
        await wait(()=>!get('#ib-quick-dialog'));
        checks.quickPrivate=draft.value==='Hola Sol de Test'&&!writes.length;
        draft.value='Privado';draft.dispatchEvent(new Event('input'));
        pending.push({...m,id:32,body:'Segunda pregunta'});
        release();
        await wait(()=>get('.ib-private .ib-log').textContent.includes('Segunda pregunta'));
        checks.private=draft===get('#ib-pending-text') && draft.value==='Privado' && !writes.length;
        await wait(()=>release);
        Inbox.configure(null);
        checks.logout=signal.aborted && !get('#tab-inbox').textContent;
        return checks;
    })()""", viewport_width=width)
    assert result and all(result.values()), result


def test_line_probe_is_private_and_never_retries_rejections(channel, controlled_pilot, monkeypatch, d1_env):
    from services import wa_health
    c, h, link, calls, _ = channel
    monkeypatch.setattr(wa_health, "SessionLocal", d1_env["SessionLocal"])
    checks = []

    def check(url, **kw):
        if url.endswith("/me"):
            return _grants()
        assert url.endswith("/123456") and kw["params"] == {"fields": "id,health_status"}
        assert not kw["allow_redirects"] and TOKEN not in url
        checks.append(1)
        res = requests.Response()
        res.status_code = 400
        res._content = b'{"error":{"code":10,"message":"private-data"}}'
        return res

    monkeypatch.setattr(requests, "get", check)
    wa_health.check()
    assert checks == [1] and not calls
    res = c.get(ROOT+"/health")
    assert res.json()["status"] == "denied" and res.json()["checks"][0]["code"] == 10
    assert "no-store" in res.headers["cache-control"]
    assert all(x not in res.text for x in (TOKEN, "private-data", PHONE))
    assert len(checks) == 1
    other, _ = _login("ventas@clinicasur.mx")
    assert other.get(ROOT+"/health").json() == {"status": "off", "checks": [], "attempts": []}


def _assignment(tasks=None, actor="fixture-actor"):
    res = requests.Response()
    res.status_code = 200
    res._content = json.dumps(dict(data=[
        dict(id="other", tasks=["MANAGE"]),
        dict(id=actor, tasks=["MANAGE"] if tasks is None else tasks)])).encode()
    return res


def _grants(messaging="granted", management="granted", paged=False):
    res = requests.Response()
    res.status_code = 200
    data = [dict(permission="whatsapp_business_"+name, status=status)
            for name, status in (("messaging", messaging), ("management", management)) if status]
    res._content = json.dumps(dict(id="fixture-actor", permissions=dict(
        data=data, paging={"next": "private-url"} if paged else {}))).encode()
    return res


def _line_response():
    return dict(id="123456", health_status=dict(can_send_message="AVAILABLE", entities=[
        dict(entity_type="PHONE_NUMBER", id="123456", can_send_message="AVAILABLE",
             errors=[dict(error_code=138024)]),
        dict(entity_type="WABA", id="654321", can_send_message="AVAILABLE"),
        dict(entity_type="APP", id="app-private", can_send_message="AVAILABLE"),
        dict(entity_type="BUSINESS", id="78123456", can_send_message="AVAILABLE"),
    ]))


def test_line_health_requires_matching_assets():
    from services.wa_health import messaging_status
    cfg = dict(phone_id="123456", waba_id="654321")
    data = _line_response()
    nodes = data["health_status"]["entities"]
    assert messaging_status(data, cfg) == ("reachable", None, [])
    assert messaging_status(dict(id="123456"), cfg)[0] == "unavailable"
    nodes[1].update(can_send_message="LIMITED")
    assert messaging_status(data, cfg)[0] == "limited"
    nodes[1].update(id="654322")
    assert messaging_status(data, cfg) == ("mismatch", None, [])
    nodes.pop(1)
    assert messaging_status(data, cfg)[0] == "unavailable"


def test_line_reports_alerts_separately_from_live_delivery(channel, controlled_pilot, monkeypatch, d1_env, caplog):
    from services import wa_health
    c, h, link, calls, _ = channel
    monkeypatch.setattr(wa_health, "SessionLocal", d1_env["SessionLocal"])
    data = _line_response()
    data["health_status"]["can_send_message"] = "BLOCKED"
    nodes = data["health_status"]["entities"]
    nodes[1].update(can_send_message="BLOCKED", errors=[dict(error_code=141006)])
    nodes[3].update(can_send_message="BLOCKED", errors=[
        dict(error_code=141010), dict(error_code=131000, error_description="secret-detail"),
        dict(error_code=PHONE), dict(error_code=int(PHONE)), dict(error_code=True), None])
    res = requests.Response()
    res.status_code = 200
    res._content = json.dumps(data).encode()
    monkeypatch.setattr(requests, "get", lambda *a, **kw: res)
    monkeypatch.setattr(wa_health, "check_access", lambda *_: ("granted", "managed"))
    with caplog.at_level("INFO", logger="nura.whatsapp"):
        wa_health.check()
    report = c.get(ROOT+"/health")
    assert not calls and report.json()["status"] == "blocked"
    assert report.json()["checks"][0]["issues"] == [
        dict(entity="WABA", status="blocked", codes=[141006]),
        dict(entity="BUSINESS", status="blocked", codes=[141010, 131000])]
    assert all(value not in report.text+caplog.text for value in (
        "secret-detail", "app-private", "78123456", TOKEN, PHONE, "138024"))
    view, api = urls(link(msg()))
    assert c.post(api+"/reply", json=payload(c, view), headers=h).json()["state"] == "accepted"
    assert post(c, statuses=[dict(id="wamid.out", status="delivered", recipient_id=PHONE)]).is_success
    assert c.get(ROOT+"/health").json()["status"] == "delivered_with_alerts"
    assert len(calls) == 1


def test_line_read_alone_does_not_prove_delivery(channel, controlled_pilot, monkeypatch, d1_env):
    from services import wa_health
    c, h, link, calls, _ = channel
    monkeypatch.setattr(wa_health, "SessionLocal", d1_env["SessionLocal"])
    checks = []

    def check(url, **kw):
        if url.endswith("/me"):
            return _grants()
        if url.endswith("/assigned_users"):
            return _assignment()
        checks.append(1)
        if len(checks) == 1:
            raise requests.Timeout()
        res = requests.Response()
        res.status_code = 200
        res._content = json.dumps(_line_response()).encode()
        return res

    monkeypatch.setattr(requests, "get", check)
    wa_health.check()
    assert len(checks) == 2 and not calls
    health = ROOT + "/health"
    assert c.get(health).json()["status"] == "attention"
    view, api = urls(link(msg()))
    assert c.post(api+"/reply", json=payload(c, view), headers=h).json()["state"] == "accepted"
    assert c.get(health).json()["status"] == "attention"
    assert post(c, statuses=[dict(id="wamid.out", status="delivered", recipient_id=PHONE)]).is_success
    assert c.get(health).json()["status"] == "operational"
    later = wa_replies.now() + timedelta(minutes=18)
    monkeypatch.setattr(wa_replies, "now", lambda: later)
    assert c.get(health).json()["status"] == "stale"
    assert len(calls) == 1


def test_line_health_rejection_overrides_read_success(channel, controlled_pilot, monkeypatch, d1_env):
    from services import wa_health, wa_webhook
    c, h, link, calls, _ = channel
    view, api = urls(link(msg()))
    cfg = controlled_pilot
    key = (cfg["tenant_id"], wa_webhook.scope_key((cfg["waba_id"], cfg["phone_id"])))
    with d1_env["SessionLocal"]() as db:
        wa_health.save_check(db, *key, wa_replies.now(), "reachable", None, [], "granted", "managed")
    monkeypatch.setattr(wa_replies, "submit", lambda *_: ("failed", None, 10))
    assert c.post(api+"/reply", json=payload(c, view), headers=h).json()["state"] == "failed"
    res = c.get(ROOT+"/health")
    assert res.json()["status"] == "failed" and res.json()["attempts"][0]["code"] == 10
    assert "tenemos lugar" not in res.text and PHONE not in res.text


@pytest.mark.parametrize("messaging,management,paged,expected", [
    ("declined", "granted", False, "missing_messaging"),
    ("granted", "expired", False, "missing_management"),
    (None, None, False, "missing_both"),
    (None, "granted", True, "unverified"),
    ("unexpected", "granted", False, "unverified"),
])
def test_line_detects_permission_loss_without_contact(channel, controlled_pilot, d1_env, monkeypatch,
                                                       messaging, management, paged, expected):
    from services import wa_health
    c, _, _, calls, _ = channel
    monkeypatch.setattr(wa_health, "SessionLocal", d1_env["SessionLocal"])
    seen = []

    def get(url, **kw):
        seen.append(url)
        assert kw["headers"] == {"Authorization": "Bearer " + TOKEN}
        assert TOKEN not in url and not kw["allow_redirects"]
        if url.endswith("/me"):
            return _grants(messaging, management, paged)
        res = requests.Response()
        res.status_code = 200
        res._content = json.dumps(_line_response()).encode()
        return res

    monkeypatch.setattr(requests, "get", get)
    wa_health.check()
    report = c.get(ROOT+"/health")
    assert report.json()["status"] == expected
    assert len(seen) == 2 and not calls
    assert all(v not in report.text for v in ("private-url", TOKEN, PHONE, "654321", "app-private"))
    assert report.json()["timeline"].count("gap") == 191


def test_line_history_is_durable_bounded_and_isolated(channel, controlled_pilot, d1_env, monkeypatch):
    from services import wa_health, wa_webhook
    from models import WhatsAppHealthCheck
    c, _, _, calls, _ = channel
    tenant = controlled_pilot["tenant_id"]
    key = wa_webhook.scope_key(("654321", "123456"))
    now = wa_replies.now().replace(minute=8, second=0, microsecond=0)
    monkeypatch.setattr(wa_replies, "now", lambda: now)
    with d1_env["SessionLocal"]() as db:
        for hours in (49, 47):
            wa_health.save_check(db, tenant, key, now-timedelta(hours=hours), "denied", 190, [], "unknown", "unknown")
        for tid, binding in ((tenant, "other"), (d1_env["t_b"], key)):
            wa_health.save_check(db, tid, binding, now, "denied", 8888, [], "unknown", "unknown")
        wa_health.save_check(db, tenant, key, now, "reachable", None, [], "granted", "managed")
        wa_health.save_check(db, tenant, key, now-timedelta(seconds=5), "denied", 190, [], "unknown", "unknown")
        assert db.query(WhatsAppHealthCheck).filter_by(tenant_id=tenant, binding=key).count() == 2
    monkeypatch.setattr(wa_health, "_STARTED", now)
    res = c.get(ROOT+"/health")
    data = res.json()
    assert [x["status"] for x in data["checks"]] == ["reachable", "denied"]
    assert key not in res.text and [x["code"] for x in data["checks"]] == [None, 190]
    assert data["timeline"].count("critical") == 1 and data["timeline"][-1] == "clear"
    assert len(data["timeline"]) == 192 and data["timeline"].count("gap") == 190
    monkeypatch.setattr(wa_replies, "now", lambda: now + timedelta(minutes=18))
    assert c.get(ROOT+"/health").json()["status"] == "stale"
    monkeypatch.setenv("WA_INBOX_SEND", "false")
    assert c.get(ROOT+"/health").json() == dict(status="off", checks=[], attempts=[])
    assert not calls


def test_line_warning_does_not_mask_failure_or_expired_credential():
    from services import wa_health
    now = wa_replies.now()
    sample = dict(at=now, status="blocked", issues=[dict(entity="BUSINESS", status="blocked")],
                  permissions="granted", access="managed", code=None)
    last = dict(at=now, state="failed", code=10)
    assert wa_health.monitor_status(sample, last, now) == "failed"
    assert wa_health.monitor_status(dict(sample, code=190), last, now) == "credential"
    sample["issues"][0]["entity"] = "PHONE_NUMBER"
    assert wa_health.monitor_status(sample, dict(last, state="read"), now) == "line_blocked"


@pytest.mark.parametrize("tasks,actor,want", [
    (["VIEW_TEMPLATES"], "fixture-actor", "templates_only"),
    (["DEVELOP"], "fixture-actor", "changed"),
    (["MANAGE"], "different-actor", "access_unknown"),
    (["MANAGE"], "fixture-actor", "attention"),
])
def test_line_checks_asset_even_when_both_scopes_granted(channel, controlled_pilot, monkeypatch, d1_env,
                                                         tasks, actor, want):
    from services import wa_health
    c, _, _, calls, _ = channel
    monkeypatch.setattr(wa_health, "SessionLocal", d1_env["SessionLocal"])
    seen = []

    def get(url, **kw):
        seen.append(url)
        assert not kw["allow_redirects"] and TOKEN not in url
        if url.endswith("/me"):
            assert kw["params"] == {"fields": "id,permissions"}
            return _grants()
        if url.endswith("/654321/assigned_users"):
            assert kw["params"] == {"business": "78123456", "fields": "id,tasks"}
            return _assignment(tasks, actor)
        res = requests.Response()
        res.status_code = 200
        res._content = json.dumps(_line_response()).encode()
        return res

    monkeypatch.setattr(requests, "get", get)
    wa_health.check()
    report = c.get(ROOT+"/health")
    assert report.json()["status"] == want
    assert report.json()["checks"][0]["permissions"] == "granted"
    assert len(seen) == 3 and not calls
    assert all(x not in report.text for x in (actor, "78123456", TOKEN, PHONE, "VIEW_TEMPLATES"))


def test_platform_pause_preserves_stop_and_never_expands_sender_scope(channel,d1_env):
    from models import TenantSubscription, WhatsAppInboxBlock
    c,h,link,calls,_ = channel
    view,api = urls(link(msg()))
    body = payload(c,view)
    tid = d1_env["t_a"]
    with d1_env["SessionLocal"]() as db:
        db.add(TenantSubscription(tenant_id=tid, whatsapp=False, status="active", revision=1))
        db.commit()
        assert c.get(view).json()["whatsapp"] is None
        assert c.post(api+"/reply",headers=h,json=body).status_code == 403
        assert post(c,msg("wamid.paused"),msg("wamid.stop",text={"body":"STOP"})).is_success
        assert db.query(WhatsAppInboxEvent).filter_by(tenant_id=tid).count() == 1
        assert db.query(WhatsAppInboxBlock).filter_by(tenant_id=tid).count() > 0
        db.get(TenantSubscription,tid).whatsapp=True
        db.commit()
        assert not c.post(api+"/reply",headers=h,json=body).is_success
        assert not calls
