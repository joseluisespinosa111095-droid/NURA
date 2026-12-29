"""Regression cases for a delayed provider, browser recovery and local owner shortcuts."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest

from models import AuditLogModel, ChatMessageModel, CustomerModel
from services.business_insights import BusinessQuestion, business_answer
from services.external import gemini
from tests.test_broker_frontend import _run_cdp_eval
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db


def test_missing_model_shares_deadline_and_disables_sdk_retries(monkeypatch):
    class MissingModel(Exception):
        code = 404

    client = Mock()
    monkeypatch.setenv("GEMINI_MODEL", "missing")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "replacement")
    client.models.generate_content.side_effect = [MissingModel(), SimpleNamespace(text="OK")]
    with patch.object(gemini, "get_gemini_client", return_value=client), \
         patch.object(gemini, "monotonic", side_effect=[0, 0, 5, 6]):
        assert gemini.AIService.generate_reply("Hello", [], "OWNER_ADMIN") == "OK"
    calls = client.models.generate_content.call_args_list
    options = [c.kwargs["config"].http_options for c in calls]
    assert [c.kwargs["model"] for c in calls] == ["missing", "replacement"]
    assert [o.timeout for o in options] == [7000, 7000]
    assert all(o.retry_options.attempts == 1 for o in options)


def test_deadline_drops_late_response():
    client = Mock()
    client.models.generate_content.return_value = SimpleNamespace(text="late")
    with patch.object(gemini, "get_gemini_client", return_value=client), \
         patch.object(gemini, "monotonic", side_effect=[0, 0, 13]), \
         pytest.raises(gemini.AssistantUnavailable):
        gemini.AIService.generate_reply("Hello", [], "OWNER_ADMIN")
    client.models.generate_content.assert_called_once()


def test_no_fake_replies_or_duplicate_history_on_failure(d1_env):
    client, headers = _login("ventas@tallernorte.mx")
    cid = client.post("/api/conversations", headers=headers, json={"title":"Example"}).json()["id"]
    payload = {"conversation_id":cid, "mensaje":"Can you help?"}
    sdk = Mock()
    sdk.models.generate_content.side_effect = [TimeoutError("private debug information"),
                                               TimeoutError("private backup information"),
                                               SimpleNamespace(text=" "), SimpleNamespace(text="Yes")]
    with patch.object(gemini, "get_gemini_client", return_value=sdk):
        for _ in range(2):
            r = client.post("/chat-ejecutivo", headers=headers, json=payload)
            assert r.status_code == 503 and "private" not in r.text
            assert client.get(f"/api/conversations/{cid}/messages").json() == []
        r = client.post("/chat-ejecutivo", headers=headers, json=payload)
        assert r.json() == {"conversation_id":cid, "respuesta":"Yes"}
        assert sdk.models.generate_content.call_count == 4
    with d1_env["SessionLocal"]() as db:
        assert db.query(ChatMessageModel).filter_by(conversation_id=cid).count() == 2
        logs = db.query(AuditLogModel).filter_by(event_type="AI_CHAT_REQUEST").order_by(AuditLogModel.id)
        assert [entry.outcome for entry in logs] == ["ERROR", "ERROR", "SUCCESS"]


def test_latest_context_only_and_chronological(d1_env):
    client, headers = _login("ventas@tallernorte.mx")
    cid = client.post("/api/conversations", headers=headers, json={}).json()["id"]
    with d1_env["SessionLocal"]() as db:
        at = datetime(2026, 1, 1)
        for i in range(16):
            db.add(ChatMessageModel(tenant_id=d1_env["t_a"], conversation_id=cid,
                role="user" if i%2 == 0 else "executive", content=str(i), created_at=at))
        db.commit()
    with patch("routers.assistant.AIService.generate_reply", return_value="OK") as ai:
        r = client.post("/chat-ejecutivo", headers=headers, json={"conversation_id":cid, "mensaje":"Test"})
        assert r.is_success
        assert [m.content for m in ai.call_args.kwargs["prior_messages"]] == list(map(str, range(6,16)))


def test_recent_customer_counts_are_private_local_and_scoped(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv("NURA_INTELLIGENCE_TENANTS", str(env["t_a"]))
    c, h = _login("ventas@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    endpoint = "/api/intelligence/ask"
    question = dict(intent="recent_customers", locale="es")
    with patch("routers.assistant.AIService.generate_reply") as ai:
        result = c.post(endpoint, headers=h, json=question)
        assert result.status_code == 200, result.text
        a = result.json()
        assert a["count"] == a["active_count"] == 1 and a["engine"] == "local"
        assert "Rosa" not in result.text and "amount_cents" not in a
        assert other.post(endpoint, headers=oh, json=question).status_code == 403
        monkeypatch.setenv("NURA_INTELLIGENCE_TENANTS", str(env["t_b"]))
        assert other.post(endpoint, headers=oh, json=question).json()["count"] == 0
        assert c.post(endpoint, headers=h, json=question).status_code == 403
        ai.assert_not_called()
    with env["SessionLocal"]() as db:
        assert db.query(ChatMessageModel).count() == 0
        customer = db.get(CustomerModel, env["cust_a_id"])
        now = datetime(2026, 3, 10, 15, tzinfo=ZoneInfo("America/Tijuana"))
        start = datetime(2026, 3, 4, 8, tzinfo=timezone.utc)
        customer.status = "INACTIVE"
        for instant, expected in [(start-timedelta(microseconds=1), 0), (start, 1),
                                  (now.astimezone(timezone.utc)+timedelta(seconds=1), 0)]:
            customer.created_at = instant
            db.flush()
            data = business_answer(db, env["t_a"], BusinessQuestion(**question), now)
            assert data.start_utc == start and data.count == expected and data.active_count == 0


def test_mobile_reply_without_refetch_double_send_failure_and_logout():
    results = _run_cdp_eval("""(async()=>{
        const el = id => document.getElementById(id);
        const chat = el('chat-messages'), input = el('chat-input'), send = el('send-chat-btn');
        const user = {id:12, role:'OWNER_ADMIN', tenant_id:3, enabled_modules:['CORE','COMMERCE']};
        currentUser=user;
        currentConversationId=42;
        document.cookie='csrf_token=fixture; path=/';
        NuraI18n.currentLang='es';
        const calls=[];
        let finish;
        let reply = () => new Promise(resolve => {finish=resolve;});
        window.fetch=async(url,opts={})=>{
            calls.push(url);
            return url==='/chat-ejecutivo' ? reply(opts) : new Response(null,{status:500});
        };
        input.value='Hola';
        const first=enviarMensajeChat();
        input.value='Otro';
        await enviarMensajeChat();
        const single=send.disabled && calls.length===1 && input.value==='Otro';
        finish(Response.json({conversation_id:42,respuesta:'Listo <b>texto</b>'}));
        await first;
        const immediate=calls.length===1 && chat.textContent.includes('Listo <b>texto</b>') &&
            !chat.querySelector('b') && !send.disabled;
        reply=()=>new Response(null,{status:503});
        await enviarMensajeChat();
        const restored=input.value==='Otro' && !send.disabled && chat.textContent.includes('volver a enviar');
        const original=window.setTimeout;
        try {
            window.setTimeout=(fn,ms,...args)=>original(fn, ms===18000 ? 1 : ms, ...args);
            reply=opts=>new Promise((resolve,reject)=>opts.signal.addEventListener('abort',
                ()=>reject(new DOMException('Aborted','AbortError'))));
            input.value='Lento';
            await enviarMensajeChat();
        } finally { window.setTimeout=original; }
        const timed=input.value==='Lento' && !send.disabled && chat.textContent.includes('Revisa el historial');
        reply=()=>new Promise(resolve=>{finish=resolve;});
        const last=enviarMensajeChat();
        mostrarAuthView();
        finish(Response.json({conversation_id:42,respuesta:'Private'}));
        await last;
        const cleared=!chat.textContent && !input.value && !send.disabled && currentConversationId===null;
        return {single,immediate,restored,timed,cleared};
    })()""",viewport_width=390)
    assert results and all(results.values()), results


def test_owner_shortcut_skips_chat_provider_and_conversation():
    results = _run_cdp_eval("""(async()=>{
        const by = s=>document.querySelector(s);
        currentUser={id:1,tenant_id:5,role:'OWNER_ADMIN',is_active:true,
                     business_insights:true,enabled_modules:['CORE','COMMERCE']};
        document.cookie='csrf_token=fixture; path=/';
        BusinessInsights.configure(currentUser,'fixture');
        NuraI18n.currentLang='es';
        const sent=[];
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST')sent.push([url,JSON.parse(opts.body)]);
            return Response.json({intent:'recent_customers',action:'customers',engine:'local',
                count:3,active_count:2,answer:'Clientes activos 2',timezone:'America/Tijuana',
                as_of_utc:'2026-12-28T18:00:00Z'});
        };
        switchTab('ia');
        triggerAssistantQuickPrompt('Dame un resumen de clientes recientes');
        const result=by('#insights-answer');
        for(let i=0;i<60 && result.hasAttribute('aria-busy');i++)
            await new Promise(resolve=>setTimeout(resolve,10));
        const request=sent.length===1 && sent[0][0]==='/api/intelligence/ask' &&
            sent[0][1].intent==='recent_customers' && !('mensaje' in sent[0][1]);
        const shown=result.textContent.includes('Clientes activos 2') && !!result.querySelector('button');
        return {request,shown,isolated:!by('#chat-messages').textContent.includes('Clientes activos 2')};
    })()""",viewport_width=390)
    assert results and all(results.values()), results
