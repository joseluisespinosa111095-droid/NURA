"""INT-15. Use disposable CRM records and the actual mobile shell with synthetic responses."""
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from models import AuditLogModel, ChatMessageModel, RateLimitModel, UserModel
from services.assistant_questions import local_question
from services.daily_brief import priorities
from services.sales import local_day
from tests.test_broker_frontend import _run_cdp_eval
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import accepted, BASE

ASK = "/api/intelligence/ask"
PILOT = "NURA_INTELLIGENCE_TENANTS"
BODY = {"intent": "daily_brief"}


def test_daily_priorities_grouping_local_clock_and_prompt_variants():
    for query in ("Dame mi resumen ejecutivo de hoy", "Hola, ¿qué tengo pendiente hoy?",
                  "¿Cuáles son mis tres prioridades?", "¿Qué tengo que hacer hoy?", "Resumen del día"):
        assert local_question(query) == ("daily_brief", "es")
    assert local_question("What are my priorities today?") == ("daily_brief", "en")
    assert local_question("¿Qué me recomiendas hacer hoy?")[0] == "next_steps"
    assert local_question("¿Cómo vamos este mes?")[0] == "overview"
    now = datetime(2026, 7, 1, 10, tzinfo=ZoneInfo("America/Tijuana"))
    rows = [
        dict(key="customer:1", segment=None, reason="meeting_soon", at="2026-07-01T17:30:00+00:00"),
        dict(key="customer:2", segment=None, reason="overdue"),
        dict(key="loan:3", segment=None, reason="payment_late"),
        dict(key="sale:4", segment=None, reason="payment_late"),
        dict(key="accepted:5", segment="quotes", reason="accepted"),
        dict(key="deal:6", segment="quotes", reason="expiry"),
        dict(key="missed:7", segment="recover", reason="missed"),
    ]
    actions, contacts = priorities({"priorities": rows}, now, True)
    assert [a.target for a in actions] == ["due", "collections", "accepted"]
    assert "10:30" in actions[0].why and "2" in actions[1].why
    assert contacts == 3
    partial, _ = priorities({"priorities": rows[-3:]}, now, False)
    assert [a.target for a in partial] == ["accepted", "recover"]
    assert priorities({"priorities": []}, now, True) == ([], 0)


def test_owner_home_and_chat_refresh_after_sale_and_payment(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(PILOT, str(env["t_a"]))
    c, h, quote, order = accepted(env)
    other, oh = _login("ventas@clinicasur.mx")

    def read():
        r = c.post(ASK, headers=h, json=BODY)
        assert r.status_code == 200, r.text
        assert "no-store" in r.headers["cache-control"]
        return r.json()

    with patch("routers.assistant.AIService.generate_reply") as chat, \
            patch("services.commercial_advice.get_gemini_client") as provider:
        assert c.post(ASK, json=BODY).status_code == 403
        assert c.post(ASK, headers=h, json=dict(BODY, tenant_id=env["t_b"])).status_code == 422
        assert other.post(ASK, headers=oh, json=BODY).status_code == 403
        data = read()
        assert data["actions"][0]["target"] == "accepted"
        assert data["accepted"] == 1 and data["accepted_cents"] == 150001
        assert data["sales_month"] == data["receipts_today"] == 0 and data["sales_change_bp"] is None
        assert all(x not in str(data) for x in ("COT-", "PRIVADO", "client_name", "customer_id", "phone"))
        assert data["engine"] == "local"
        monkeypatch.setenv(PILOT, f"{env['t_a']},{env['t_b']}")
        clean = other.post(ASK, headers=oh, json=dict(BODY, locale="en")).json()
        assert clean["accepted_cents"] == 0 and clean["actions"] == []
        assert "No tasks" in clean["answer"]
        order.update(amount=50000, months=1, first_due=local_day().isoformat())
        sale = c.post(quote + "/sale", headers=h, json=order).json()
        data = read()
        assert data["accepted"] == 0 and data["sales_today"] == data["sales_month"] == 150001
        assert data["balance"] == 100001 and data["receipts_today"] == 50000 and data["overdue"] == 0
        assert data["actions"][0]["target"] == "collections"
        prompt = {"mensaje": "Dame mi resumen del día"}
        result = c.post("/chat-ejecutivo", headers=h, json=prompt)
        assert result.json()["transient"] and "1,500.01" in result.json()["respuesta"]
        assert "no-store" in result.headers["cache-control"]
        pay = dict(amount=100001, expected_balance=100001, method="cash", key=str(uuid4()))
        assert c.post(BASE+f"/sales/{sale['id']}/payments", headers=h, json=pay).is_success
        paid = read()
        assert paid["actions"] == [] and paid["balance"] == 0 and paid["receipts_today"] == 150001
        with patch("services.daily_brief.get_daily_queue", side_effect=RuntimeError("private")):
            failure = c.post(ASK, headers=h, json=BODY)
            assert failure.status_code == 503 and "private" not in failure.text
        with patch("routers.assistant.still_authorized", return_value=False):
            assert c.post(ASK, headers=h, json=BODY).status_code == 403
        with env["SessionLocal"]() as db:
            assert db.query(ChatMessageModel).count() == 0
            assert not db.query(RateLimitModel).filter(RateLimitModel.bucket_key.like("INTELLIGENCE:%")).first()
            events = db.query(AuditLogModel).filter_by(event_type="BUSINESS_QUERY", resource_id="daily_brief").all()
            assert {"SUCCESS", "ERROR", "DENIED"} <= {e.outcome for e in events}
            assert all(not e.details_json for e in events)
            db.get(UserModel, env["u_a"]).role = "SALES_AGENT"
            db.commit()
        assert c.post("/chat-ejecutivo", headers=h, json=prompt).status_code == 403
        assert c.post(ASK, headers=h, json=BODY).status_code == 403
        provider.assert_not_called()
        chat.assert_not_called()


def test_daily_mobile_owner_actions_retry_and_stale_responses():
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s);
        const user={id:15,tenant_id:18,role:'OWNER_ADMIN',business_insights:true,is_active:true,
            enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        document.cookie='csrf_token=sample; path=/';
        currentUser=user;
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');
        get('#auth-view').classList.add('hidden');
        get('#tab-home').classList.add('active');
        BusinessInsights.configure(user,'sample');
        applyShellMode(false,user);
        const root=get('#executive-day');
        const data={intent:'daily_brief',engine:'local',as_of_utc:new Date().toISOString(),timezone:user.crm_timezone,
            currency:'MXN',total:7,sales_today:394900,sales_month:1000000,sales_prior:800000,sales_change_bp:2500,
            balance:220010,overdue:14010,accepted:3,accepted_cents:123400,follow_ups:2,
            receipts_today:15000,receipts_month:65000,actions:[
                {title:'Prepara tu próxima cita',why:'En la próxima hora · 10:30',target:'due'},
                {title:'Revisa la cobranza',why:'Pagos <b>vencidos</b>',target:'collections'},
                {title:'Ver cotizaciones',why:'Aceptadas · 3',target:'accepted'}]};
        const finished=async()=>{
            for(let n=0;n<80 && root.hasAttribute('aria-busy');n++) await new Promise(r=>setTimeout(r,10));
            if(root.hasAttribute('aria-busy')) throw Error('Timeout');
        };
        const sent=[], clicks=[];
        window.openPriorityQueue=key=>clicks.push(key);
        NuraSales.periodReport=(key,when)=>clicks.push(key+'-'+when);
        window.fetch=async(url,opts={})=>{sent.push([url,opts]);return Response.json(data)};
        NuraHome.loading();
        await finished();
        const request=sent.length===1 && sent[0][0]==='/api/intelligence/ask' &&
            sent[0][1].cache==='no-store' && sent[0][1].headers['X-CSRF-Token']==='sample' &&
            JSON.parse(sent[0][1].body).intent==='daily_brief';
        const rendered=!root.hidden && root.offsetHeight>0 && root.scrollWidth<=root.clientWidth+1 &&
            root.textContent.includes('3,949.00') && root.textContent.includes('+25.00%') &&
            !root.querySelector('.day-focus strong b') && !root.querySelector('.day-focus small b') &&
            root.querySelectorAll('.day-focus button').length===3;
        root.querySelector('.day-figures button').click();
        for(const button of root.querySelectorAll('.day-focus button')) button.click();
        const navigation=clicks.join(',')==='sales-today,due,collections,accepted';
        window.fetch=async()=>new Response('',{status:503});
        root.querySelector('header button').click();
        await finished();
        const retry=root.textContent.includes('Reintentar') && !root.textContent.includes('3,949');
        window.fetch=async()=>Response.json({...data,actions:[],total:0});
        root.querySelector('header button').click();
        await finished();
        const empty=root.textContent.includes('Sin pendientes') && !root.querySelector('.day-focus button');
        let finish;
        window.fetch=()=>new Promise(resolve=>finish=resolve);
        NuraHome.loading();
        BusinessInsights.configure(null);
        NuraHome.configure(null);
        finish(Response.json(data));
        await new Promise(r=>setTimeout(r,25));
        const cleared=root.hidden && !root.textContent;
        currentUser={...user,role:'SALES_AGENT',business_insights:false};
        NuraHome.configure(currentUser);
        let path;
        window.fetch=async url=>{path=url;return Response.json({total:0})};
        NuraHome.loading();
        await new Promise(r=>setTimeout(r,20));
        const ordinary=root.hidden && path==='/api/daily-queue?brief=true' && !get('#home-brief').hidden;
        return {request,rendered,navigation,retry,empty,cleared,ordinary};
    })()""", viewport_width=390)
    assert result and all(result.values()), result
