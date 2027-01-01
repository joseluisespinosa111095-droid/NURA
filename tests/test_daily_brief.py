"""INT-15. Use disposable CRM records and the actual mobile shell with synthetic responses."""
from datetime import datetime
from unittest.mock import patch

import pytest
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
        const root=get('#executive-day'), report=get('#executive-sales');
        const rect = s => get(s).getBoundingClientRect();
        const visible = s => get(s).getClientRects().length > 0;
        const ordinaryHome = () => NuraHome.render({active_customers:7,open_leads:4,call_list_today:1},{
            local_time:'2026-12-28T10:00:00-08:00',open_quotes_count:2,open_pipeline_amount:4520,
            won_month_amount:5320,follow_ups_due:2,sales:{
                received_today:15000,received_month:65000,sold_today:394900,sold_month:1000000,
                balance:220010,overdue:14010,overdue_installments:1,customers:2,overdue_customers:1,payments_today:1
            }});
        const firstCard = () => visible('#home-sale') && visible('#dash-new-quote') &&
            visible('#dash-today-appointments-card') &&
            rect('#dash-today-appointments-card').top >= Math.max(rect('#home-sale').bottom,rect('#dash-new-quote').bottom)-1 &&
            rect('#dash-today-appointments-card').bottom <= rect('#executive-day').top + 1 &&
            rect('#executive-day').bottom <= rect('#executive-sales').top + 1;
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
        // Ordinary summary may arrive late. The first card stays put and there is one set of figures.
        ordinaryHome();
        const order = firstCard() && !visible('#home-tasks') && !visible('#dash-commerce-section') &&
            !visible('#home-brief') && !get('#tab-home').innerText.includes('Ventas comerciales');
        const rendered=!root.hidden && root.offsetHeight>0 && root.scrollWidth<=root.clientWidth+1 &&
            report.offsetHeight>0 && report.scrollWidth<=report.clientWidth+1 &&
            report.innerText.includes('3,949') &&
            report.innerText.includes('2,200.10') && report.innerText.includes('140.10') &&
            report.innerText.includes('4,520') && !root.innerText.includes('$') &&
            !root.querySelector('.day-focus strong b') && !root.querySelector('.day-focus small b') &&
            root.querySelectorAll('.day-focus button').length===3;
        report.querySelector('.day-figures button').click();
        for(const button of root.querySelectorAll('.day-focus button')) button.click();
        const buttons=report.querySelectorAll('.day-toggle button');
        buttons[1].click();
        const month=report.innerText.includes('10,000') && !report.innerText.includes('3,949') &&
            report.innerText.includes('+25%') && report.innerText.includes('2,200.10') &&
            buttons[1].getAttribute('aria-pressed')==='true';
        report.querySelectorAll('.day-figures button')[1].click();
        report.querySelector('summary').click();
        const breakdown=report.innerText.includes('Aceptadas sin venta') && report.innerText.includes('1,234') &&
            report.innerText.includes('Cotizaciones aceptadas este mes') && report.innerText.includes('Llamadas de hoy') &&
            report.scrollWidth<=report.clientWidth+1;
        report.querySelector('details button').click();
        const navigation=clicks.join(',')==='sales-today,due,collections,accepted,receipts-month,accepted';
        window.fetch=async()=>new Response('',{status:503});
        NuraDaily.refresh();
        await finished();
        const retry=root.textContent.includes('Reintentar') && report.hidden && !report.textContent &&
            visible('#dash-commerce-section') && visible('#home-tasks') && visible('#dash-today-appointments-card');
        window.fetch=async()=>Response.json({...data,actions:[],total:0,accepted:0,accepted_cents:0,
            balance:0,overdue:0,sales_today:0,sales_month:0,receipts_today:0,receipts_month:0,
            sales_prior:0,sales_change_bp:null});
        root.querySelector('header button').click();
        await finished();
        report.querySelectorAll('.day-toggle button')[1].click();
        const empty=root.textContent.includes('Sin pendientes') && !root.querySelector('.day-focus button') &&
            report.querySelector('.day-trend').hidden && !report.innerText.includes('%') &&
            !report.querySelector('.day-overdue') && !report.textContent.includes('Aceptadas sin venta') && firstCard();
        let finish;
        window.fetch=()=>new Promise(resolve=>finish=resolve);
        NuraHome.loading();
        BusinessInsights.configure(null);
        NuraHome.configure(null);
        finish(Response.json(data));
        await new Promise(r=>setTimeout(r,25));
        const cleared=root.hidden && !root.textContent && report.hidden && !report.textContent;
        currentUser={...user,role:'SALES_AGENT',business_insights:false};
        NuraHome.configure(currentUser);
        let path;
        window.fetch=async url=>{path=url;return Response.json({total:0})};
        NuraHome.loading();
        await new Promise(r=>setTimeout(r,20));
        ordinaryHome();
        const ordinary=visible('#executive-day') && visible('#executive-sales') && !visible('#dash-commerce-section')
            && !visible('#home-tasks') && !visible('#home-brief') && path==='/api/daily-queue?brief=true'
            && !root.innerText.includes('Intelligence') && report.innerText.includes('3,949')
            && !visible('#home-progress');
        return {request,order,rendered,month,breakdown,navigation,retry,empty,cleared,ordinary};
    })()""", viewport_width=390)
    assert result and all(result.values()), result


@pytest.mark.parametrize("width", [390, 1280])
def test_shared_commercial_home_and_owner_progress(width):
    checks = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), visible=s=>get(s)?.getClientRects().length>0;
        await new Promise(r=>setTimeout(r,150));
        const owner={id:33,tenant_id:7,role:'OWNER_ADMIN',is_active:true,enabled_modules:['CORE','COMMERCE'],
            crm_timezone:'America/Tijuana',business_insights:false};
        const history=Array.from({length:12},(_,i)=>({month:'2026-'+String(i+1).padStart(2,'0'),
            sold:10000*(i+1),collected:5000*(i+1)}));
        const progress={history,goals:{sold:100000,sold_bp:12000,collected:120000,collected_bp:5000}};
        const data={monthly_progress:progress,local_time:'2026-12-29T10:00:00-08:00',
            open_pipeline_amount:325,open_quotes_count:1,won_month_amount:25,follow_ups_due:1,
            sales:{sold_month:120000,received_month:60000,sold_today:30000,received_today:10000,
                   balance:60000,overdue:0,overdue_installments:0}};
        const calls=[], checks={};
        window.fetch=async(url,opts={})=>{
            calls.push(url);
            if(url==='/api/daily-queue?brief=true')return Response.json({total:2,accepted:1,accepted_cents:5000});
            if(url==='/api/commerce/monthly-report')return new Response('',{status:503});
            return Response.json({items:[],total:0});
        };
        currentUser=owner;
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');get('#auth-view').classList.add('hidden');
        get('#tab-home').classList.add('active');
        applyShellMode(false,owner);
        NuraHome.configure(owner);
        NuraHome.loading();
        NuraHome.render({active_customers:5,open_leads:1,call_list_today:1,call_list_overdue:0},data);
        await new Promise(r=>setTimeout(r,40));
        const card=get('#home-progress');
        checks.shared=visible('#executive-day') && visible('#executive-sales') && !visible('#home-tasks')
            && !visible('#dash-commerce-section') && !visible('#home-brief') && visible('#dash-today-appointments-card')
            && get('#executive-day').innerText.includes('Aceptadas sin venta');
        checks.private=!calls.some(x=>x.includes('/intelligence/'))&&!get('#executive-day').textContent.includes('Intelligence');
        get('#executive-sales .day-toggle button:last-child').click();
        checks.month=get('#executive-sales').innerText.includes('1,200')&&get('#executive-sales').innerText.includes('600');
        checks.goals=visible('#home-progress')&&card.innerText.includes('120%')&&card.innerText.includes('50%')
            &&card.querySelectorAll('progress').length===2&&card.scrollWidth<=card.clientWidth+1;
        card.querySelector('.mr-bars button').click();
        checks.chart=card.querySelectorAll('.mr-bars button').length===12&&card.innerText.includes('enero')
            &&card.innerText.includes('100.00')&&!calls.includes('/api/commerce/monthly-report');
        card.querySelector('.home-line button').click();
        checks.link=calls.filter(x=>x==='/api/commerce/monthly-report').length===1&&get('#act-monthly').getAttribute('aria-pressed')==='true';
        checks.cleared=card.hidden&&!card.textContent;
        Activation.reset();
        NuraHome.configure(null);
        get('#tab-home').classList.add('active');
        currentUser={...owner,id:54,tenant_id:19,role:'SALES_AGENT'};
        NuraHome.configure(currentUser);
        NuraHome.render({},data);
        checks.agent=!card.textContent&&card.hidden&&visible('#executive-sales')&&!get('#executive-day').textContent.includes('Aceptadas sin venta');
        currentUser={...owner,enabled_modules:['CORE']};
        NuraHome.configure(currentUser);
        checks.core=card.hidden&&get('#executive-sales').hidden&&get('#executive-day').hidden;
        return checks;
    })()""", viewport_width=width)
    assert len(checks) == 9 and all(checks.values()), checks
