"""Simulated Meta catalog and submissions, isolated tenants and fictitious appointments."""
from datetime import timedelta
import json

import pytest
import requests

from models import (AuditLogModel, CustomerModel, InteractionModel, UserModel,
                    WhatsAppAppointmentConsent, WhatsAppInboxReply)
from services import wa_replies as wa
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from tests.test_wa_inbox import PHONE, msg, post, setup
from tests.test_wa_replies import channel, urls, TOKEN, payload

TEMPLATE = dict(id="45678", name="recordatorio_cita", language="es_MX", status="APPROVED",
                category="UTILITY", components=[dict(type="BODY", text="Tu cita es el {{1}} a las {{2}}.")])
GRANT = dict(scope="appointment_reminders", source="signed", reference="DEMO-44", granted_on="2026-01-01",
             confirm=True)


@pytest.fixture
def reminder(channel, d1_env, monkeypatch):
    c, h, link, sends, creds = channel
    creds["appointment_templates"] = [TEMPLATE["id"]]
    monkeypatch.setenv("WA_INBOX_REMINDERS", "true")
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([creds]))
    lookups, rows = [], [TEMPLATE.copy()]

    def lookup(url, **kwargs):
        assert url == "https://graph.facebook.com/v27.0/654321/message_templates"
        assert not kwargs["allow_redirects"] and kwargs["headers"]["Authorization"] == "Bearer " + TOKEN
        lookups.append(kwargs["params"])
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({"data": rows}).encode()
        return response

    monkeypatch.setattr(requests, "get", lookup)
    timestamp = int((wa.now() - timedelta(days=3)).timestamp())
    view, api = urls(link(msg(timestamp=str(timestamp))))
    result = c.post("/api/leads/calendar", json=dict(customer_id=d1_env["cust_a_id"],
                    scheduled_at="2033-01-10T18:30:00Z", activity_type="MEETING"), headers=h)
    assert result.status_code == 201, result.text
    data = c.get(view).json()
    assert data["whatsapp"]["reminders"] and data["whatsapp"]["reason"] == "expired"
    snapshot = dict(reply_to=data["whatsapp"]["reply_to"], last_id=data["messages"][-1]["id"])
    return c, h, view, api+"/reminders", snapshot, sends, lookups, rows


def prepare(reminder):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    grant = c.post(url+"/consent", json={**GRANT, **snapshot}, headers=h)
    assert grant.is_success, grant.text
    preview = c.get(url, params=snapshot)
    assert preview.status_code == 200, preview.text
    assert preview.headers["cache-control"] == "no-store"
    assert all(v not in preview.text for v in (PHONE, TOKEN, GRANT["reference"]))
    result = preview.json()
    assert result["consent"] == dict(source="signed", granted_on=GRANT["granted_on"])
    appointment, template = result["appointments"][0], result["templates"][0]
    assert len(lookups) == 1 and not sends
    return dict(**snapshot, appointment_id=appointment["id"], scheduled_at=appointment["scheduled_at"],
                template_id=template["id"], revision=template["revision"], confirm=True)


def test_expired_window_appointment_only_and_receipt(reminder, d1_env):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    assert c.get(url, params=snapshot).json() == {"consent": None}
    assert not lookups
    request = prepare(reminder)
    regular = url.replace("/reminders", "/reply")
    assert c.post(regular, headers=h, json=payload(c, view)).status_code == 409
    with d1_env["SessionLocal"].begin() as db:
        db.get(CustomerModel, d1_env["cust_a_id"]).phone_primary = "5551231234"
    result = c.post(url, headers=h, json=request)
    assert result.is_success and result.json()["state"] == "accepted", result.text
    assert len(lookups) == 2 and len(sends) == 1
    sent = sends[0]
    assert sent["type"] == "template" and sent["to"] == PHONE and "context" not in sent
    assert sent["template"] == dict(name=TEMPLATE["name"], language={"code":"es_MX"},
        components=[dict(type="body", parameters=[dict(type="text", text="2033-01-10"),
                                                   dict(type="text", text="10:30 PST")])])
    assert c.post(url, headers=h, json=request).status_code == 409
    receipt = dict(status="delivered", id="wamid.out", recipient_id=PHONE)
    assert post(c, statuses=[receipt]).is_success
    detail = c.get(view).json()
    latest = detail["messages"][-1]
    assert latest["template"] == TEMPLATE["name"] and latest["delivery"] == "delivered"
    assert latest["body"] == "Tu cita es el 2033-01-10 a las 10:30 PST."
    assert detail["state"] == "pending" and "waiting_since" in detail and "response_seconds" not in detail
    request.update(last_id=latest["id"])
    assert c.post(url, headers=h, json=request).status_code == 409
    assert len(sends) == 1
    with d1_env["SessionLocal"]() as db:
        grant = db.query(WhatsAppAppointmentConsent).one()
        item = db.query(WhatsAppInboxReply).one()
        assert item.consent_id == grant.id and item.appointment_id == request["appointment_id"]
        assert grant.actor_id == d1_env["u_a"] and grant.reference == GRANT["reference"]
        logs = db.query(AuditLogModel).filter(AuditLogModel.event_type.in_(
            ("WA_APPOINTMENT_OPT_IN", "WA_INBOX_REMINDER"))).all()
        assert len(logs) == 2
        for log in logs:
            assert all(v not in str(log.details_json) for v in (PHONE, TOKEN, latest["body"], GRANT["reference"]))


def test_consent_privileges_and_data_minimization(reminder, d1_env, monkeypatch):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    grant = {**snapshot, **GRANT}
    other, oh = _login("ventas@clinicasur.mx")
    assert other.get(url, params=snapshot).status_code in (403,404)
    assert other.post(url+"/consent", json=grant, headers=oh).status_code in (403,404)
    assert c.post(url+"/consent", json=grant).status_code == 403
    assert c.post(url+"/consent", json=dict(grant, confirm=False), headers=h).status_code == 403
    for extra in (dict(scope="marketing"), dict(reference="a@example.invalid"), dict(granted_on="2099-01-01"),
                  dict(reference=""), dict(source="guess"), dict(to=PHONE), dict(confirm=1)):
        assert c.post(url+"/consent", json={**grant, **extra}, headers=h).status_code == 422
    fake = dict(**snapshot, appointment_id=1, template_id=TEMPLATE["id"], scheduled_at="2033-01-10T18:30:00Z",
                revision="a"*64, confirm=True)
    assert c.post(url, json=fake, headers=h).status_code == 409
    with monkeypatch.context() as ctx:
        ctx.delenv("WA_INBOX_REMINDERS")
        assert c.get(view).json()["whatsapp"]["reminders"] is False
        assert c.post(url+"/consent", json=grant, headers=h).status_code == 403
        assert c.post(url, json=fake, headers=h).status_code == 403
    assert c.post(url+"/consent", json=grant, headers=h).is_success
    assert c.post(url+"/consent", json=grant, headers=h).status_code == 409
    with d1_env["SessionLocal"].begin() as db:
        db.get(UserModel, d1_env["u_a"]).role = "SALES_AGENT"
    assert c.get(url, params=snapshot).status_code == 403
    assert c.post(url, json=fake, headers=h).status_code == 403
    assert not sends and not lookups


def test_catalog_rechecked_cannot_replace_destination_or_appointment(reminder, d1_env, monkeypatch):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    request = prepare(reminder)
    assert c.post(url, json=request).status_code == 403
    assert c.post(url, json=dict(request, confirm=False), headers=h).status_code == 403
    for extra in (dict(body="free text"), dict(to=PHONE), dict(tenant_id=1), dict(parameters=["x"])):
        assert c.post(url, json={**request, **extra}, headers=h).status_code == 422
    for extra in (dict(appointment_id=555), dict(template_id="98765"), dict(scheduled_at="2033-02-01T18:30:00Z")):
        assert c.post(url, json={**request, **extra}, headers=h).status_code == 409
    for field in (dict(status="PENDING"), dict(status="REJECTED"), dict(status="PAUSED"), dict(status="DISABLED"),
                  dict(id="99999"), dict(category="MARKETING"), dict(components=[]),
                  dict(components=[dict(type="BODY", text="Your appointment {{1}}")]),
                  dict(components=[*TEMPLATE["components"], {"type":"BUTTONS"}])):
        rows[0] = {**TEMPLATE, **field}
        assert c.get(url, params=snapshot).json()["templates"] == []
        assert c.post(url, json=request, headers=h).status_code == 409
    rows[0] = dict(TEMPLATE, components=[dict(type="BODY", text="Otro {{1}} {{2}}")])
    assert c.post(url, json=request, headers=h).status_code == 409
    rows[0] = TEMPLATE
    with monkeypatch.context() as ctx:
        def fail(*args, **kwargs):
            raise requests.Timeout(TOKEN)
        ctx.setattr(requests, "get", fail)
        result = c.post(url, json=request, headers=h)
        assert result.status_code == 503 and TOKEN not in result.text
    with d1_env["SessionLocal"].begin() as db:
        item = db.get(InteractionModel, request["appointment_id"])
        item.next_follow_up_at += timedelta(hours=2)
    assert c.post(url, json=request, headers=h).status_code == 409
    with d1_env["SessionLocal"].begin() as db:
        item = db.get(InteractionModel, request["appointment_id"])
        item.next_follow_up_at = None
    assert c.get(url, params=snapshot).json()["appointments"] == []
    assert c.post(url, json=request, headers=h).status_code == 409
    assert not sends


def test_new_inbound_and_stop_while_verifying_template(reminder, monkeypatch):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    request = prepare(reminder)
    lookup = requests.get

    def withdraw(*args, **kwargs):
        assert post(c, msg("wamid.stop", text={"body":"BAJA"})).is_success
        return lookup(*args, **kwargs)

    monkeypatch.setattr(requests, "get", withdraw)
    assert c.post(url, json=request, headers=h).status_code == 409
    assert c.get(view).json()["whatsapp"]["reason"] == "blocked"
    assert c.post(url+"/consent", json={**GRANT, **snapshot}, headers=h).status_code == 409
    assert not sends


def test_no_consent_inheritance_or_retry_after_timeout(reminder, channel, monkeypatch):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    request = prepare(reminder)
    _, _, link, _, _ = channel

    def timeout(*args, **kwargs):
        sends.append(kwargs["json"])
        raise requests.Timeout()

    monkeypatch.setattr(requests, "post", timeout)
    assert c.post(url, json=request, headers=h).json()["state"] == "unknown"
    latest = c.get(view).json()["messages"][-1]
    assert latest["delivery"] == "unknown"
    request.update(last_id=latest["id"])
    assert c.post(url, json=request, headers=h).status_code == 409
    assert len(sends) == 1
    from tests.test_wa_replies import USER_ID
    link(msg("wamid.other", from_user_id=USER_ID))
    detail = c.get(view).json()
    snap = dict(last_id=detail["messages"][-1]["id"], reply_to=detail["whatsapp"]["reply_to"])
    assert c.get(url, params=snap).json() == {"consent": None}
    assert c.post(url, json={**request, **snap}, headers=h).status_code == 409


def test_unreviewed_identity_and_manual_withdrawal(reminder):
    c, h, view, url, snapshot, sends, lookups, rows = reminder
    request = prepare(reminder)
    assert post(c, msg("wamid.review")).is_success
    assert c.get(url, params=snapshot).status_code == 409
    assert c.post(url, json=request, headers=h).status_code == 409
    stop = url.replace("/reminders", "/stop")
    assert c.post(stop, headers=h, json=dict(**snapshot, confirm=True)).is_success
    assert c.get(view).json()["whatsapp"]["reason"] == "blocked"
    assert not sends


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_opt_in_review_and_confirmation(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=async fn=>{
            for(let i=0;i<180;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        const user={id:3,tenant_id:8,role:'OWNER_ADMIN',enabled_modules:['CORE'],full_name:'Equipo'};
        currentUser=user;
        document.cookie='csrf_token=remind; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        NuraI18n.currentLang='es';
        if(WIDTH===390)document.documentElement.dataset.nuraTheme='dark';
        const person={kind:'customer',name:'Ana <em>Test</em>',id:2,state:'ACTIVE',phone:'5550001111'};
        const created=new Date().toISOString();
        const item={id:12,name:person.name,channel:'whatsapp',state:'pending',updated:created,preview:'Hello',unread:0};
        const text='Cita <b>demo</b> el {{1}} a las {{2}}.';
        const record={id:5,date:'2033-01-10',time:'10:30 PST',scheduled_at:'2033-01-10T10:30:00-08:00'};
        const template={id:'45678',name:'cita',language:'es_MX',body:text,revision:'a'.repeat(64)};
        const writes=[],checks={};
        let consent=null,sent=false;
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST'){
                const body=JSON.parse(opts.body);
                writes.push({url,body});
                if(url.endsWith('/consent'))consent=body;
                if(url.endsWith('/reminders'))sent=true;
                return Response.json({id:12});
            }
            if(url.includes('/reminders?'))return Response.json({consent,templates:[template],appointments:[record]});
            if(url.endsWith('/templates'))return Response.json({business:'Taller',items:[]});
            if(url.includes('/pending?'))return Response.json({enabled:false});
            if(url.endsWith('/team'))return Response.json({user_id:3,items:[]});
            if(url.includes('/summary'))return Response.json({user_id:3,tenant_id:8,unread:0});
            if(url.endsWith('/threads/12')){
                const messages=[{id:21,body:'Hello',created,direction:'incoming',author:'Equipo',source:'whatsapp_cloud'}];
                if(sent)messages.push({id:22,body:'Cita',created,direction:'outgoing',author:'Equipo',
                    source:'whatsapp_cloud',template:'cita',delivery:'accepted'});
                return Response.json({...item,person,messages,whatsapp:{reply_to:21,reason:'expired',
                    reminders:true,hint:'•••• 3333',until:created}});
            }
            return Response.json({items:[item]});
        };
        applyShellMode(false,user);
        switchTab('inbox');
        await wait(()=>get('.ib-item'));
        click('.ib-item');
        await wait(()=>get('#ib-wa-reminder'));
        checks.expired=!get('#ib-wa-reply');
        const draft=get('#ib-body');
        draft.value='Nota privada';
        draft.dispatchEvent(new Event('input'));
        click('#ib-wa-reminder');
        await wait(()=>get('#ib-consent'));
        const form=get('#ib-consent');
        form.elements.source.value='signed';
        form.elements.granted_on.value='2026-01-01';
        form.elements.reference.value='DEMO-44';
        checks.attest=!form.checkValidity() && !writes.length;
        form.querySelector('input[type=checkbox]').checked=true;
        form.requestSubmit();
        await wait(()=>get('#ib-review-reminder'));
        checks.grant=writes.length===1 && writes[0].url.endsWith('/consent') &&
            writes[0].body.scope==='appointment_reminders' && writes[0].body.confirm;
        click('#ib-review-reminder');
        const dialog=get('#ib-dialog');
        checks.preview=get('.ib-preview').textContent.includes('2033-01-10 a las 10:30 PST') &&
            !get('#ib-dialog b') && !get('#ib-dialog em') && !dialog.textContent.includes('Nota privada') &&
            dialog.textContent.includes('3333') && dialog.scrollWidth<=dialog.clientWidth+1;
        click('#ib-close');
        checks.cancel=writes.length===1 && !get('#ib-dialog').open;
        click('#ib-wa-reminder');
        await wait(()=>get('#ib-review-reminder'));
        click('#ib-review-reminder');
        const send=get('#ib-send-reminder');
        send.click();send.click();
        await wait(()=>get('.ib-log')?.textContent.includes('Recordatorio · Aceptado por Meta'));
        checks.once=writes.length===2 && writes[1].url.endsWith('/12/reminders') &&
            writes[1].body.appointment_id===5 && writes[1].body.template_id==='45678' &&
            !writes[1].body.to && !writes[1].body.body && writes[1].body.confirm;
        checks.draft=get('#ib-body').value==='Nota privada';
        checks.layout=get('.ib-frame').scrollWidth<=get('.ib-frame').clientWidth+1 && get('.ib-log').clientHeight>0;
        Inbox.configure(null);
        return checks;
    })()""".replace('WIDTH', str(width)), viewport_width=width)
    assert result and all(result.values()), result
