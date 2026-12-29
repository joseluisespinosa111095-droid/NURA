"""Owner metrics, isolated AI boundary and quota, using only synthetic data."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from models import (AuditLogModel, ChatMessageModel, CommercePayment as Payment,
                    CommerceQuoteModel as Quote, CommerceSale as Sale, RateLimitModel, UserModel)
from services.assistant_questions import local_question
from services.business_insights import BusinessQuestion, business_answer
from services.commercial_advice import DAILY_LIMIT, reserve
from services.commercial_metrics import prior_cutoff, REVIEW_INTENTS
from tests.test_broker_frontend import _run_cdp_eval
from tests.test_business_insights_ui import SETUP
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login

ZONE = ZoneInfo("America/Tijuana")
NOW = datetime(2026, 3, 12, 10, 30, tzinfo=ZONE)
PILOT = "NURA_INTELLIGENCE_TENANTS"
ASK = "/api/intelligence/ask"
CHAT = "/chat-ejecutivo"


def seed(db, env):
    t, cid, uid = env["t_a"], env["cust_a_id"], env["u_a"]
    start = NOW.replace(day=1, hour=0, minute=0).astimezone(timezone.utc)
    prior = prior_cutoff(NOW).astimezone(timezone.utc)
    for i, status in enumerate(("closed_won","closed_won","closed_lost")):
        db.add(Quote(tenant_id=t, customer_id=cid, quote_number=f"COT-{i}", status=status,
                     total_amount=100, created_at=start, updated_at=start))
    db.flush()
    quote = db.query(Quote).filter_by(tenant_id=t, quote_number="COT-0").one()
    # One earlier sale at the comparable cutoff, another just outside, two current, one future.
    for i, (at, amount, deposit) in enumerate([(prior,30000,10000),
            (prior+timedelta(seconds=1),9000,9000), (start,10000,1000),
            (NOW.astimezone(timezone.utc),5001,5001), (NOW.astimezone(timezone.utc)+timedelta(seconds=1),123,123)]):
        sale=Sale(tenant_id=t, number=f"VTA-{i}", created_at=at, total=amount, deposit=deposit,
            quote_id=quote.id if i==2 else None, direct_key=None if i==2 else str(uuid4()),
            customer_id=cid, months=1 if amount>deposit else 0,
            first_due=NOW.date()-timedelta(days=1) if amount>deposit else None,
            lines=[dict(description="Private service", quantity100=150, subtotal=amount)])
        db.add(sale)
        db.flush()
        db.add(Payment(tenant_id=t, sale_id=sale.id, number=f"PAY-{i}", request_key=str(uuid4()),
             customer_name="Private name", actor_id=uid, method="cash", amount=deposit,
             balance=amount-deposit, created_at=at))
        if i==0:
            db.add(Payment(tenant_id=t, sale_id=sale.id, number="PAY-late", request_key=str(uuid4()),
                 customer_name="Private name", actor_id=uid, method="cash", amount=15000,
                 balance=5000, created_at=start))
    db.add(AuditLogModel(tenant_id=t, actor_user_id=uid, event_type="COMMERCE_SALE_REGISTERED",
                        resource_type="commerce_sale", resource_id="VTA-2", outcome="SUCCESS"))
    db.commit()


def test_totals_as_of_comparison_conversion_and_tenant_scope(d1_env):
    env=d1_env
    with env["SessionLocal"]() as db:
        seed(db,env)
        def read(intent, tenant=env["t_a"]):
            return business_answer(db,tenant,BusinessQuestion(intent=intent),NOW)
        data=read("overview").figures
        assert data["sales_cents"]==read("sales_mtd").amount_cents==15001
        assert data["sales_count"]==2 and data["ticket_cents"]==7501
        assert data["sales_prior_cents"]==30000 and data["sales_change_bp"]==-5000
        assert read("previous_sales").figures["total_cents"]==39000
        assert read("today_sales").figures["total_cents"]==5001
        assert data["receipts_cents"]==21001 and data["earlier_receipts_cents"]==15000
        assert data["balance_cents"]==data["overdue_cents"]==14000
        assert data["new_balance_cents"]==9000
        assert (data["quotes"],data["accepted"],data["converted"],data["conversion_bp"])==(3,2,1,3333)
        assert "Private service" in read("products").answer and "150.01" in read("products").answer
        assert "Sin atribuir" in read("team").answer
        for intent in REVIEW_INTENTS:
            other=read(intent,env["t_b"])
            assert "Private" not in other.answer
            assert all(value in (0,None) for value in other.figures.values())
        assert read("overview",env["t_b"]).figures["sales_change_bp"] is None
    assert prior_cutoff(NOW).hour==10 and prior_cutoff(NOW).utcoffset()!=NOW.utcoffset()
    assert prior_cutoff(NOW.replace(day=31)).day==28
    assert prior_cutoff(NOW.replace(year=2024,day=31)).day==29
    assert prior_cutoff(NOW.replace(month=1)).year==2025


def test_questions_in_context_and_safety():
    assert local_question("Hola, ¿cómo vamos este mes?")==("overview","es")
    assert local_question("¿Por qué estoy vendiendo menos este mes?")==("compare_sales","es")
    assert local_question("Y el mes pasado?", "receipts")==("previous_receipts","es")
    assert local_question("And today?", "sales")==("today_sales","en")
    assert local_question("Y el mes pasado?")[0]=="clarify_metric"
    assert local_question("¿Cuánto vendí en enero?")[0]=="clarify_metric"
    assert local_question("¿Cuánto dinero tenemos pendiente de cobrar?")[0]=="balances"
    assert local_question("¿Qué me recomiendas hacer hoy para vender más?")[0]=="next_steps"
    assert local_question("¿Qué productos se venden más?")[0]=="products"
    assert local_question("Cuantas cotizaciones se hicieron y cuantas se cerraron?")[0]=="conversion"
    assert local_question("¿Qué me recomiendas si vendí $100 a Cliente Demo?")[0]=="clarify_metric"
    assert local_question("Cómo va mi equipo?")[0]=="team"


def test_http_owner_synthetic_ai_and_isolation(d1_env,monkeypatch):
    env=d1_env
    monkeypatch.setenv(PILOT,str(env["t_a"]))
    with env["SessionLocal"]() as db:
        seed(db,env)
    c,h=_login("ventas@tallernorte.mx")
    other,oh=_login("ventas@clinicasur.mx")
    sdk=Mock()
    sdk.models.generate_content.side_effect=[SimpleNamespace(text="collect_overdue"),
        SimpleNamespace(text="invented $99"),TimeoutError()]
    with patch("routers.assistant.datetime") as clock, \
         patch("services.commercial_advice.get_gemini_client",return_value=sdk), \
         patch("routers.assistant.AIService.generate_reply") as chat:
        clock.now.return_value=NOW
        def ask(text,**extra):
            return c.post(CHAT,headers=h,json={"mensaje":text,**extra})
        assert c.post(ASK,headers=h,json={"intent":"overview","tenant_id":env["t_b"]}).status_code==422
        assert c.post(ASK,json={"intent":"next_steps"}).status_code==403
        assert other.post(CHAT,headers=oh,json={"mensaje":"¿Cómo vamos este mes?"}).status_code==403
        current=ask("¿Cuánto vendimos este mes?")
        assert current.status_code==200 and current.json()["topic"]=="sales"
        assert "no-store" in current.headers["cache-control"] and current.json()["transient"]
        assert "390.00" in ask("¿Y el mes pasado?",topic="sales").json()["respuesta"]
        assert ask("¿Y el mes pasado?",topic="secret").status_code==422
        assert c.post(ASK,headers=h,json={"intent":"overview"}).json()["engine"]=="local"
        sdk.models.generate_content.assert_not_called()
        response=c.post(ASK,headers=h,json={"intent":"next_steps"})
        assert response.status_code==200,response.text
        data=response.json()
        assert data["engine"]=="gemini" and data["remaining"]==19 and "140.00" in data["advice"]
        payload=sdk.models.generate_content.call_args.kwargs["contents"]
        assert not any(ch.isdigit() for ch in payload)
        assert "Private" not in payload and "COT-" not in payload and "VTA-" not in payload
        assert "sales_down" in payload and "collect_overdue" in payload
        assert "review_quotes" not in payload and "close_accepted" in payload
        for _ in range(2):
            res=ask("¿Qué me recomiendas?")
            assert res.json()["review"]["ai_status"]=="unavailable" and "invented" not in res.text
        with env["SessionLocal"]() as db:
            for n in range(4, DAILY_LIMIT + 1):
                assert reserve(db,env["t_a"],NOW)==n
        limited=ask("¿Qué me recomiendas?").json()["review"]
        assert limited["ai_status"]=="limit" and limited["engine"]=="local" and limited["remaining"]==0
        assert sdk.models.generate_content.call_count==3
        chat.assert_not_called()
        with env["SessionLocal"]() as db:
            assert db.query(ChatMessageModel).count()==0
            assert all(not x.details_json for x in db.query(AuditLogModel).filter(
                AuditLogModel.event_type.in_(["BUSINESS_QUERY","BUSINESS_ADVICE"])))
            user=db.get(UserModel,env["u_a"])
            user.role="SALES_AGENT"
            db.commit()
        assert ask("¿Cómo vamos este mes?").status_code==403


def test_quota_and_business_midnight(d1_env):
    env=d1_env
    with env["SessionLocal"]() as db:
        for i in range(DAILY_LIMIT):
            assert reserve(db,env["t_a"],NOW)==i+1
        assert reserve(db,env["t_a"],NOW) is None
        assert reserve(db,env["t_b"],NOW)==1
        assert reserve(db,env["t_a"],NOW.replace(hour=23,minute=59)) is None
        assert reserve(db,env["t_a"],(NOW+timedelta(days=1)).replace(hour=0,minute=0))==1
        assert db.query(RateLimitModel).filter(RateLimitModel.attempt_count==20).count()==1


def test_mobile_owner_review_topic_and_private_answers():
    outcome=_run_cdp_eval("(async()=>{" + SETUP + """
        const summary={intent:'overview', source:'Resumen comercial', as_of_utc:sale.as_of_utc,
          timezone:user.crm_timezone, engine:'local', currency:'MXN',answer:'Periodo de prueba',
          figures:{sales_cents:15001,sales_count:2,sales_prior_cents:30000,sales_change_bp:-5000,
                   receipts_cents:21001,receipts_prior_cents:0,receipts_change_bp:null,
                   balance_cents:14000,overdue_cents:14000,ticket_cents:7501,quotes:3,
                   converted:1,conversion_bp:3333}};
        reply=body=>Response.json(body.intent==='overview' ? summary :
          {...summary,intent:body.intent,engine:'gemini',advice:'Prioriza <em>cobros</em>',remaining:19,ai_status:'selected'});
        button('overview').click();
        await finished();
        const totals=result.textContent.includes('150.01') && result.textContent.includes('33.33%') &&
            result.querySelectorAll('.insight-summary>div').length===4 && panel.scrollWidth<=panel.clientWidth+1;
        by('[data-review=next_steps]').click();
        await finished();
        const privateAdvice=result.textContent.includes('19 de 20') && !result.querySelector('em')
            && requests.length===2 && JSON.parse(requests[1].opts.body).intent==='next_steps';
        const sent=[];
        const input=by('#chat-input');
        currentConversationId=47;
        window.fetch=async(url,opts={})=>{
            sent.push(JSON.parse(opts.body));
            return Response.json({conversation_id:47,transient:true,source:'compare_sales',topic:'sales',
              respuesta:'Totales privados',review:{source:'Ventas',timezone:summary.timezone,as_of_utc:sale.as_of_utc}});
        };
        input.value='Cuánto vendimos hoy';
        await enviarMensajeChat();
        input.value='Y el mes pasado?';
        await enviarMensajeChat();
        const follow=sent.length===2 && !sent[0].topic && sent[1].topic==='sales' &&
            !JSON.stringify(sent[1]).includes('privados') && by('#chat-messages').textContent.includes('Ventas');
        BusinessInsights.reset();
        const cleared=!BusinessInsights.topic() && !by('#chat-messages').textContent.includes('privados');
        return {totals,privateAdvice,follow,cleared};
    })()""",viewport_width=390)
    assert outcome and all(outcome.values()),outcome
