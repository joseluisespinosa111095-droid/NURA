"""Owner-only contact priorities with synthetic data. No external communication."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from models import (AuditLogModel, ChatMessageModel, CommerceQuoteModel, CustomerModel,
                    InteractionModel, LeadModel, RateLimitModel, UserModel)
from services.assistant_questions import local_question
from services.contact_guidance import _guide
from tests.test_broker_frontend import _run_cdp_eval
from tests.test_business_insights_ui import SETUP
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from tests.test_commerce_sales import accepted

ASK = "/api/intelligence/ask"
CHAT = "/chat-ejecutivo"
PILOT = "NURA_INTELLIGENCE_TENANTS"
BODY = {"intent": "contact_plan"}


def test_intents_timing_expiry_and_no_unverified_collection_amounts():
    for question in ("¿A quién doy seguimiento hoy?", "¿A quién debo contactar hoy?",
                     "A qué clientes les doy seguimiento", "Dame recomendaciones comerciales personalizadas"):
        assert local_question(question) == ("contact_plan", "es")
    assert local_question("Who should I follow up with today?") == ("contact_plan", "en")
    assert local_question("¿Cómo abordo a Cliente Demo?")[0] == "clarify_contact"
    assert local_question("¿Qué me recomiendas hacer hoy?")[0] == "next_steps"
    now = datetime(2026, 7, 1, 12, tzinfo=ZoneInfo("America/Tijuana"))
    payment = dict(entity_type="sale", due_date="2026-06-30", amount_cents=99999, reference_code="VTA-3")
    plan = _guide(payment, "payment_late", None, now, True)
    assert "30/06/2026" in plan[1] and "999" not in str(plan) and "VTA-3" not in plan[3]
    meeting = dict(entity_type="customer", activity_type="MEETING", next_action_at="2026-07-01T18:00:00Z")
    plan = _guide(meeting, "overdue", None, now, True)
    assert plan[3] is None and "11:00" in plan[1]
    quote = SimpleNamespace(valid_until=date(2026, 6, 30))
    task = dict(entity_type="deal", reference_code="COT-22")
    assert _guide(task, "overdue", quote, now, True)[3] is None
    quote.valid_until = date(2026, 7, 2)
    draft = _guide(task, "expiry", quote, now, True)[3]
    assert "02/07/2026" in draft and "COT" not in draft
    task["next_action_at"] = "2026-07-05T20:00:00Z"
    assert _guide(task, "quote_idle", quote, now, True) is None


def test_private_contact_selection_sale_and_session_boundaries(d1_env, monkeypatch):
    env = d1_env
    c, h, q, sale = accepted(env)
    other, oh = _login("ventas@clinicasur.mx")
    ref = dict(kind="customer", id=env["cust_a_id"])
    monkeypatch.setenv(PILOT, str(env["t_a"]))
    with patch("routers.assistant.AIService.generate_reply") as chat, \
            patch("services.commercial_advice.get_gemini_client") as provider:
        assert c.post(ASK, json=BODY).status_code == 403
        for bad in (dict(BODY, tenant_id=env["t_b"]), dict(BODY, contact=dict(ref, id=-1)),
                    dict(BODY, contact=dict(ref, id=True)), dict(BODY, contact=dict(ref, phone="private"))):
            assert c.post(ASK, headers=h, json=bad).status_code == 422
        assert other.post(ASK, headers=oh, json=BODY).status_code == 403
        response = c.post(ASK, headers=h, json=BODY)
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["cache-control"]
        data = response.json()
        assert data["engine"] == "local" and len(data["items"]) == 1
        item = data["items"][0]
        assert item["id"] == ref["id"] and item["kind"] == "customer"
        assert item["draft"].startswith("Hola Rosa.") and "COT-" not in item["draft"]
        assert "aceptada" in item["evidence"] and "PRIVADO" not in response.text and "5544332211" not in response.text
        result = c.post(CHAT, headers=h, json={"mensaje":"¿A quién debo contactar hoy?"})
        assert result.json()["transient"] and result.json()["review"]["items"] == [item]
        assert "no-store" in result.headers["cache-control"]
        clarification = c.post(CHAT, headers=h, json={"mensaje":"¿Cómo abordo a Cliente Demo?"})
        assert clarification.json()["source"] == "clarify" and "Demo" not in clarification.text
        monkeypatch.setenv(PILOT, f"{env['t_a']},{env['t_b']}")
        assert other.post(ASK, headers=oh, json=dict(BODY, contact=ref)).json()["items"] == []
        assert c.post(ASK, headers=h, json=dict(BODY, contact=dict(ref, kind="lead"))).json()["items"] == []
        assert c.post(q+"/sale", headers=h, json=sale).is_success
        assert c.post(ASK, headers=h, json=dict(BODY, contact=ref)).json()["items"] == []
        with patch("routers.assistant.still_authorized", return_value=False):
            assert c.post(ASK, headers=h, json=BODY).status_code == 403
        with patch("services.contact_guidance.get_daily_queue", side_effect=RuntimeError("private-note")):
            r = c.post(ASK, headers=h, json=BODY)
            assert r.status_code == 503 and "private-note" not in r.text
        with env["SessionLocal"]() as db:
            assert db.query(ChatMessageModel).count() == 0
            assert not db.query(RateLimitModel).filter(RateLimitModel.bucket_key.like("INTELLIGENCE:%")).first()
            logs = db.query(AuditLogModel).filter_by(event_type="BUSINESS_QUERY", resource_id="contact_plan").all()
            assert logs and all(not entry.details_json for entry in logs)
            db.get(UserModel, env["u_a"]).role = "SALES_AGENT"
            db.commit()
        assert c.post(ASK, headers=h, json=BODY).status_code == 403
        assert c.post(CHAT, headers=h, json={"mensaje":"¿A quién doy seguimiento hoy?"}).status_code == 403
        provider.assert_not_called()
        chat.assert_not_called()


def test_ranking_deduplication_conversion_and_inactive_contact(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(PILOT, str(env["t_a"]))
    c, h, _, _ = accepted(env)
    cid = env["cust_a_id"]
    with env["SessionLocal"]() as db:
        t, uid = env["t_a"], env["u_a"]
        lead = LeadModel(tenant_id=t, lead_number="L-CONVERTED", stage="CONVERTED", converted_customer_id=cid,
                         full_name="Former label", phone_primary="5544332211", phone_primary_normalized="5544332211",
                         owner_user_id=uid, created_by_user_id=uid)
        db.add(lead)
        db.flush()
        db.add(CommerceQuoteModel(tenant_id=t, lead_id=lead.id, quote_number="COT-LINK",
                                  status="closed_won", total_amount=25))
        for i in range(6):
            number = str(5500010000+i)
            db.add(LeadModel(tenant_id=t, lead_number="L-"+str(i), full_name="Demo "+str(i),
                             phone_primary=number, phone_primary_normalized=number, stage="NEW",
                             owner_user_id=uid, created_by_user_id=uid,
                             created_at=datetime.now(timezone.utc)-timedelta(days=5+i)))
        db.commit()
        cards = c.post(ASK, headers=h, json=BODY).json()["items"]
        assert len(cards) == 5 and cards[0]["id"] == cid and cards[0]["kind"] == "customer"
        assert sum(row["kind"] == "customer" for row in cards) == 1
        assert "Former label" not in str(cards)
        db.get(CustomerModel, cid).status = "INACTIVE"
        db.commit()
        assert all(row["kind"] == "lead" for row in c.post(ASK, headers=h, json=BODY).json()["items"])


def test_new_profile_only_until_logged_contact(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(PILOT, str(env["t_a"]))
    c, h = _login("ventas@tallernorte.mx")
    ref = dict(kind="customer", id=env["cust_a_id"])
    def read():
        return c.post(ASK, headers=h, json=dict(BODY, locale="en", contact=ref)).json()["items"]
    assert read()[0]["draft"].startswith("Hi Rosa.")
    with env["SessionLocal"]() as db:
        db.add(InteractionModel(tenant_id=env["t_a"], customer_id=ref["id"], created_by_user_id=env["u_a"],
                                interaction_type="CALL", content="Private notes"))
        db.commit()
        assert not read()


def test_mobile_shortlist_profile_local_draft_and_late_reply():
    result = _run_cdp_eval("(async()=>{" + SETUP + """
        Directory.configure(user);
        const row={id:3,kind:'customer',name:'Rosa <em>Demo</em>',title:'Retoma la cotización',
            evidence:'COT-7 · Seguimiento',approach:'Verifica el alcance',draft:'Hola Rosa. ¿Retomamos la propuesta?'};
        const plan={intent:'contact_plan',engine:'local',as_of_utc:sale.as_of_utc,timezone:user.crm_timezone,
            items:[row],answer:'Seguimiento',source:'Tu Día'};
        reply=()=>Response.json(plan);
        button('contact_plan').click();
        await finished();
        const shortlist=!!result.querySelector('.cp-person') && !result.querySelector('em') &&
            result.textContent.includes(row.name) && panel.scrollWidth<=panel.clientWidth+1;
        const person={kind:'customer',id:3,name:'Rosa',code:'CL-3',state:'ACTIVE',activity:[],quotes:[],sales:[]};
        const calls=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST') calls.push([url,JSON.parse(opts.body)]);
            return Response.json(url==='/api/intelligence/ask'?plan:url==='/api/directory/customer/3'?person:{items:[],total:0});
        };
        result.querySelector('.cp-person').click();
        await until(()=>by('[data-do=coach]'));
        by('[data-do=coach]').click();
        await until(()=>by('#contact-guidance summary'));
        by('#contact-guidance summary').click();
        const field=by('#contact-guidance textarea');
        const draft=field.value===row.draft && !field.readOnly && !by('#contact-guidance a');
        field.value='Editado';
        const scoped=calls.length===1 && calls[0][0]==='/api/intelligence/ask' &&
            calls[0][1].contact.kind==='customer' && calls[0][1].contact.id===3 && !result.textContent;
        by('[data-do=coach]').click();
        let finish;
        window.fetch=()=>new Promise(resolve=>finish=resolve);
        by('[data-do=coach]').click();
        BusinessInsights.configure(null);
        Directory.configure(null);
        finish(Response.json(plan));
        await tick();
        const cleared=!by('#contact-guidance') && !by('.contact-plan');
        return {shortlist,draft,scoped,cleared};
    })()""", viewport_width=390)
    assert result and all(result.values()), result
