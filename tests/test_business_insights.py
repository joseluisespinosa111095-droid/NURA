"""Signed-in owner queries on migrated synthetic databases. Never call the chat provider."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from models import (AuditLogModel, ChatMessageModel, CommercePayment, CommerceQuoteModel,
                    CommerceSale, ConversationModel, TenantModuleModel, UserModel)
from services.business_insights import BusinessQuestion, business_answer
from services.sales import local_day
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from tests.test_commerce_sales import accepted, BASE

URL = "/api/intelligence/ask"
FLAG = "NURA_INTELLIGENCE_TENANTS"
OWNER = "ventas@tallernorte.mx"
SALES = "sales_mtd"
RECEIPTS = "receipts_mtd"
QUOTES = "accepted_unconverted"


def ask(client, headers, intent=SALES, **extra):
    return client.post(URL, headers=headers, json=dict(intent=intent, **extra))


def test_opt_in_session_csrf_modules_and_role_rechecked(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.delenv(FLAG, raising=False)
    c, h = _login(OWNER)
    assert "business_insights" not in c.get("/api/auth/me").json()
    assert ask(c, h).status_code == 403
    monkeypatch.setenv(FLAG, f"*, {env['t_b']}0")
    assert ask(c, h).status_code == 403
    monkeypatch.setenv(FLAG, f" {env['t_a']}, {env['t_c']}")
    assert c.get("/api/auth/me").json()["business_insights"] is True
    assert ask(c, {}).status_code == 403
    assert ask(c, h).status_code == 200
    other, oh = _login("ventas@clinicasur.mx")
    assert ask(other, oh).status_code == 403
    core, ch = _login("owner@despachocore.mx")
    assert ask(core, ch).status_code == 403
    with env["SessionLocal"]() as db:
        owner = db.get(UserModel, env["u_a"])
        for role in ("SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER"):
            owner.role = role
            db.commit()
            assert ask(c, h).status_code == 403
            assert not c.get("/api/auth/me").json().get("business_insights")
        owner.role = "OWNER_ADMIN"
        db.query(TenantModuleModel).filter_by(tenant_id=env["t_a"], module_code="COMMERCE").one().is_enabled = False
        db.commit()
        assert ask(c, h).status_code == 403
    c.cookies.clear()
    assert ask(c, h).status_code in (401, 403)


def test_reject_input_and_fail_closed(d1_env, monkeypatch):
    monkeypatch.setenv(FLAG, str(d1_env["t_a"]))
    c, h = _login(OWNER)
    with patch("routers.assistant.business_answer", side_effect=RuntimeError("private")) as read:
        for fields in (dict(tenant_id=d1_env["t_b"]), dict(role="OWNER_ADMIN"), dict(locale="zz"),
                       dict(prompt="input"), dict(intent="profit"), dict(conversation_id=1)):
            assert ask(c, h, **fields).status_code == 422
        assert c.post(URL+"?tenant_id=1", headers=h, json={"intent": SALES}).status_code == 422
        read.assert_not_called()
        result = ask(c, h)
        assert result.status_code == 503
        assert "amount_cents" not in result.text and "private" not in result.text


def test_api_reconciles_with_commerce_and_my_day_without_chat(d1_env, monkeypatch):
    env = d1_env
    monkeypatch.setenv(FLAG, f"{env['t_a']},{env['t_b']}")
    c, h, q, payload = accepted(env)
    other, oh = _login("ventas@clinicasur.mx")
    with patch("routers.assistant.AIService") as provider:
        pending = ask(c, h, QUOTES)
        assert pending.status_code == 200, pending.text
        assert "no-store" in pending.headers["cache-control"]
        pending = pending.json()
        brief = c.get("/api/daily-queue?brief=true").json()
        assert pending["amount_cents"] == brief["accepted_cents"] == 150001
        assert pending["count"] == brief["accepted"] == 1
        assert len(pending["references"]) == 1 and pending["start_utc"] is None
        assert "PRIVADO" not in str(pending) and "Rosa" not in str(pending)
        assert not ask(other, oh, QUOTES).json()["references"]
        payload.update(amount=50000, months=1, first_due=local_day().isoformat())
        sale = c.post(q + "/sale", json=payload, headers=h).json()
        assert ask(c, h, QUOTES).json()["count"] == 0
        payment = dict(key=str(uuid4()), amount=25000, method="cash", expected_balance=100001)
        assert c.post(f"{BASE}/sales/{sale['id']}/payments", headers=h, json=payment).is_success
        sold = ask(c, h, SALES, locale="en").json()
        receipts = ask(c, h, RECEIPTS).json()
        summary = c.get(BASE + "/summary").json()["sales"]
        assert sold["amount_cents"] == sold["ticket_cents"] == summary["sold_month"] == 150001
        assert "Average" in sold["answer"] and sold["count"] == 1
        assert receipts["amount_cents"] == summary["received_month"] == 75000
        assert receipts["count"] == 2 and receipts["prior_sales_cents"] == 0
        assert ask(other, oh, SALES).json()["ticket_cents"] is None
        assert ask(other, oh, RECEIPTS).json()["amount_cents"] == 0
        provider.assert_not_called()
        assert not provider.mock_calls
    with env["SessionLocal"]() as db:
        assert not db.query(ChatMessageModel).count() and not db.query(ConversationModel).count()
        logs = db.query(AuditLogModel).filter_by(event_type="BUSINESS_QUERY", tenant_id=env["t_a"]).all()
        assert {row.resource_id for row in logs} == {SALES, RECEIPTS, QUOTES}
        assert all(row.actor_user_id == env["u_a"] and not row.details_json for row in logs)


def test_local_midnight_prior_sale_receipt_cutoff_and_half_cent(d1_env):
    zone = ZoneInfo("America/Tijuana")
    cutoff = datetime(2026, 12, 28, 10, tzinfo=zone)
    first = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    moment = timedelta(microseconds=1)
    tenant = d1_env["t_a"]
    with d1_env["SessionLocal"]() as db:
        for i, (when, amount) in enumerate(((first-moment, 300000), (first, 101),
                                              (cutoff.astimezone(timezone.utc), 100),
                                              (cutoff.astimezone(timezone.utc)+moment, 500))):
            # The first sale is paid in December, after a November booking.
            sale = CommerceSale(tenant_id=tenant, direct_key=str(uuid4()), number=f"VTA-{i}",
                                total=amount, deposit=amount if i else 0, created_at=when,
                                customer_id=d1_env["cust_a_id"], months=0 if i else 1,
                                first_due=None if i else cutoff.date())
            db.add(sale)
            db.flush()
            db.add(CommercePayment(tenant_id=tenant, sale_id=sale.id, actor_id=d1_env["u_a"],
                number=f"REC-{i}", request_key=str(uuid4()), amount=amount, balance=0, method="cash",
                customer_name="Sample", created_at=when if i else cutoff.astimezone(timezone.utc)))
        db.flush()
        sold = business_answer(db, tenant, BusinessQuestion(intent=SALES), cutoff)
        assert (sold.start_utc, sold.count, sold.amount_cents, sold.ticket_cents) == (first, 2, 201, 101)
        receipts = business_answer(db, tenant, BusinessQuestion(intent=RECEIPTS), cutoff)
        assert (receipts.count, receipts.amount_cents, receipts.prior_sales_cents) == (3, 300201, 300000)


def test_reference_cap_does_not_shrink_totals(d1_env):
    tenant = d1_env["t_a"]
    with d1_env["SessionLocal"]() as db:
        for i in range(7):
            db.add(CommerceQuoteModel(tenant_id=tenant, customer_id=d1_env["cust_a_id"],
                quote_number=f"COT-{i}", status="closed_won" if i < 6 else "closed_lost",
                total_amount=Decimal("1250.51")))
        db.flush()
        result = business_answer(db, tenant, BusinessQuestion(intent=QUOTES), datetime.now(timezone.utc))
        assert result.count == 6 and result.amount_cents == 750306
        assert result.references == [f"COT-{i}" for i in range(5)]


def test_platform_override_precedes_legacy_list_and_keeps_roles(d1_env, monkeypatch):
    from models import TenantSubscription
    from services.subscriptions import snapshot
    from services.commercial_advice import reserve
    tenant = d1_env["t_a"]
    monkeypatch.delenv(FLAG, raising=False)
    c, h = _login(OWNER)
    with d1_env["SessionLocal"]() as db:
        db.add(TenantSubscription(tenant_id=tenant, intelligence=True, revision=1, status="active"))
        db.commit()
        snap = snapshot(db, tenant)
        assert snap["intelligence_enabled"] and snap["advice_used"] == 0
        reserve(db, tenant, datetime.now(ZoneInfo(snap["timezone"])))
        assert snapshot(db, tenant)["advice_used"] == 1
        assert snapshot(db, d1_env["t_b"])["advice_used"] == 0
        assert c.get("/api/auth/me").json()["business_insights"] is True
        assert ask(c,h).is_success
        monkeypatch.setenv(FLAG,str(tenant))
        db.get(TenantSubscription,tenant).intelligence=False
        db.commit()
        assert "business_insights" not in c.get("/api/auth/me").json()
        assert ask(c,h).status_code == 403
        db.get(TenantSubscription,tenant).intelligence=None
        db.commit()
        assert ask(c,h).is_success
        db.get(UserModel,d1_env["u_a"]).role="SALES_AGENT"
        db.commit()
        assert ask(c,h).status_code == 403
