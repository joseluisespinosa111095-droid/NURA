"""Local assistant replies and resilience when the external model is unavailable."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from models import (AuditLogModel, ChatMessageModel, ConversationModel, CustomerModel, LeadModel,
                    TenantModuleModel, UserModel)
from services.assistant_questions import local_question
from services.external import gemini
from tests.test_broker_frontend import _run_cdp_eval
from tests.test_business_insights_ui import SETUP
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

TOTAL = "Hola! Cuántos clientes tenemos?"
HELP = "En qué otras cosas me puedes ayudar?"
CHAT = "/chat-ejecutivo"
FLAG = "NURA_INTELLIGENCE_TENANTS"


def test_informal_questions_and_filters():
    for text in (TOTAL, "Hola, NURA. ¿CUÁNTOS CLIENTES TENEMOS?", "cuantos clientes tengo",
                 "¿Cuántos clientes registrados hay en total?", "Dame el total de clientes, por favor"):
        assert local_question(text) == ("total_customers", "es")
    assert local_question("Hi! How many clients do we have?") == ("total_customers", "en")
    assert local_question(HELP) == ("help", "es")
    assert local_question("Hola Nura") == ("help", "es")
    assert local_question("What else can you help me with?") == ("help", "en")
    assert local_question("¿Cuántos clientes se registraron en los últimos 7 días?") == ("recent_customers", "es")
    for text in ("¿Cuántos clientes tenemos en Tijuana?", "Cuántos clientes compraron ayer?",
                 "Cuántos clientes tenemos que no han pagado?", "Cuántos clientes tenemos este mes?"):
        assert local_question(text) == ("clarify", "es")
    assert local_question("Hola, redacta un mensaje para mis clientes") is None


def test_owner_sees_directory_total_without_saving_or_sending_to_provider(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(FLAG, str(env["t_a"]))
    client, h = _login("ventas@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    with env["SessionLocal"]() as db:
        db.get(CustomerModel, env["cust_a_id"]).created_at = datetime.now(timezone.utc) - timedelta(days=40)
        for suffix, tenant, owner, linked in [
            ("01", env["t_a"], env["u_a"], None),
            ("02", env["t_a"], env["u_a"], env["cust_a_id"]),
            ("03", env["t_b"], env["u_b"], None),
        ]:
            db.add(LeadModel(tenant_id=tenant, lead_number="L-"+suffix, full_name="Private fixture",
                phone_primary="55500000"+suffix, phone_primary_normalized="55500000"+suffix,
                owner_user_id=owner, created_by_user_id=owner, converted_customer_id=linked,
                stage="CONVERTED" if linked else "NEW"))
        db.commit()
    assert client.get("/api/directory?page_size=1").json()["total"] == 2
    with patch("routers.assistant.AIService.generate_reply") as provider:
        result = client.post(CHAT, headers=h, json={"mensaje":TOTAL})
        assert result.status_code == 200, result.text
        assert "no-store" in result.headers["cache-control"]
        assert result.json() == {"respuesta":"Tienes 2 clientes registrados.", "transient":True,
                                 "source":"directory", "conversation_id":None}
        assert client.get("/api/conversations").json() == []
        recent = client.post("/api/intelligence/ask", headers=h, json={"intent":"recent_customers"})
        assert recent.json()["count"] == 0
        assert other.post(CHAT, headers=oh, json={"mensaje":TOTAL}).status_code == 403
        cid = client.post("/api/conversations", headers=h, json={"title":"Example"}).json()["id"]
        payload = {"mensaje":TOTAL, "conversation_id":cid}
        assert client.post(CHAT, headers=h, json=payload).json()["conversation_id"] == cid
        assert client.get(f"/api/conversations/{cid}/messages").json() == []
        monkeypatch.setenv(FLAG, str(env["t_b"]))
        assert other.post(CHAT, headers=oh, json=payload).status_code == 403
        answer = other.post(CHAT, headers=oh, json={"mensaje":"How many customers do I have?"})
        assert answer.json()["respuesta"] == "You have 1 registered customer."
        provider.assert_not_called()
    with env["SessionLocal"]() as db:
        assert db.query(ChatMessageModel).count() == 0 and db.query(ConversationModel).count() == 1
        success = db.query(AuditLogModel).filter_by(event_type="BUSINESS_QUERY", resource_id="total_customers",
            outcome="SUCCESS", tenant_id=env["t_a"]).all()
        assert len(success) == 2 and all(not entry.details_json for entry in success)


def test_help_zero_permissions_filters_and_failure_never_call_provider(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(FLAG, str(env["t_b"]))
    client, h = _login("ventas@clinicasur.mx")
    def send(text):
        return client.post(CHAT, headers=h, json={"mensaje":text})
    with patch("routers.assistant.AIService.generate_reply") as provider:
        assert send(TOTAL).json()["respuesta"] == "Tienes 0 clientes registrados."
        assert "Mi negocio" in send(HELP).json()["respuesta"]
        assert client.post(CHAT, json={"mensaje":TOTAL}).status_code == 403
        with patch("routers.assistant.business_answer", side_effect=RuntimeError("private")) as read:
            assert send("¿Cuántos clientes pagaron ayer?").json()["source"] == "clarify"
            read.assert_not_called()
            failure = send(TOTAL)
            assert failure.status_code == 503 and "private" not in failure.text
        with env["SessionLocal"]() as db:
            user = db.get(UserModel, env["u_b"])
            user.role = "SALES_AGENT"
            db.commit()
            assert send(TOTAL).status_code == 403
            assert "Mi negocio" not in send(HELP).json()["respuesta"]
            user.role = "OWNER_ADMIN"
            db.query(TenantModuleModel).filter_by(tenant_id=env["t_b"],module_code="COMMERCE").one().is_enabled=False
            db.commit()
            assert send(TOTAL).status_code == 403
        provider.assert_not_called()
        assert client.get("/api/conversations").json() == []


@pytest.mark.parametrize("code", [503, 504, 403, 429])
def test_general_chat_uses_one_alternate_only_for_availability_errors(monkeypatch, code):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_FALLBACK_MODELS", raising=False)
    sdk = Mock()
    problem = RuntimeError("private")
    problem.code = code
    sdk.models.generate_content.side_effect = [problem, SimpleNamespace(text="Answer")]
    with patch.object(gemini, "get_gemini_client", return_value=sdk), \
         patch.object(gemini, "monotonic", side_effect=[0, 0, 7, 10]):
        if code in (403,429):
            with pytest.raises(gemini.AssistantUnavailable):
                gemini.AIService.generate_reply("Write a note", [], "OWNER_ADMIN")
            sdk.models.generate_content.assert_called_once()
            return
        assert gemini.AIService.generate_reply("Write a note", [], "OWNER_ADMIN") == "Answer"
        calls = sdk.models.generate_content.call_args_list
        assert [call.kwargs["model"] for call in calls] == ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
        assert [call.kwargs["config"].http_options.timeout for call in calls] == [7000,5000]
        assert calls[1].kwargs["config"].thinking_config.thinking_level.value == "LOW"


def test_mobile_private_inline_answers_disappear_and_late_results_are_ignored():
    result = _run_cdp_eval("(async()=>{" + SETUP + """
        const chat=by('#chat-messages'), input=by('#chat-input');
        currentConversationId=null;
        const answer=(text,source='directory')=>Response.json({
            transient:true, source, respuesta:text, conversation_id:null
        });
        const calls=[];
        let respond=()=>answer('Tienes 2 clientes registrados.');
        window.fetch=async(url, opts={})=>{
            if(url!=='/chat-ejecutivo') return Response.json([]);
            calls.push(JSON.parse(opts.body));
            return respond();
        };
        const send=text=>{ input.value=text; return enviarMensajeChat(); };
        await send('Hola! Cuántos clientes tenemos?');
        const shown=chat.textContent.includes('Tienes 2 clientes registrados.') &&
            chat.textContent.includes('historial') && currentConversationId===null && calls.length===1;
        respond=()=>answer('Puedo ayudarte <b>hoy</b>', 'help');
        await send('En qué otras cosas me puedes ayudar?');
        const help=chat.textContent.includes('Puedo ayudarte <b>hoy</b>') && !chat.querySelector('b') &&
            !chat.textContent.includes('2 clientes');
        let finish;
        respond=()=>new Promise(resolve=>{finish=resolve});
        const lateCount=send('Cuantos clientes tengo?');
        BusinessInsights.reset();
        finish(answer('Private count'));
        await lateCount;
        const cleared=!chat.textContent.includes('Private count') && !chat.textContent.includes('ayudarte')
            && !by('#send-chat-btn').disabled;
        return {shown,help,cleared};
    })()""", viewport_width=390)
    assert result and all(result.values()), result
