"""Commercial register races on a migrated, disposable PostgreSQL database."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from models import CommercePayment, CustomerModel, TenantModel, UserModel
from routers.sales import Abono, CashCount, DirectSale, close_register, direct, pay
from services.cash_close import history, save_close, snapshot
from services.sales import collect, local_day

URL = os.getenv("NURA_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Requires disposable PostgreSQL")


@pytest.fixture
def register():
    url = make_url(URL)
    assert url.get_backend_name() == "postgresql" and url.host in ("localhost", "127.0.0.1")
    assert url.database == "nura_ci"
    engine = create_engine(url, connect_args={"options": "-c statement_timeout=12000"})
    sessions = sessionmaker(engine, autoflush=False)
    try:
        with sessions.begin() as db:
            tag = uuid4().hex[:12]
            tenant = TenantModel(name="Dental", slug="pilot-" + tag, is_active=True)
            db.add(tenant)
            db.flush()
            actors = [UserModel(tenant_id=tenant.id, email=f"{role}-{tag}@example.invalid",
                                full_name=role, role=role, password_hash="unused", is_active=True)
                      for role in ("OWNER_ADMIN", "OPERATIONS_OFFICER")]
            db.add_all(actors)
            db.flush()
            customer = CustomerModel(tenant_id=tenant.id, customer_number="CUST-00001",
                full_legal_name="Paciente Demo", first_name="Paciente", last_name="Demo",
                phone_primary="5550000000", phone_primary_normalized="5550000000",
                status="ACTIVE", owner_user_id=actors[0].id, created_by_user_id=actors[0].id)
            db.add(customer)
            db.flush()
            tid, cid, users = tenant.id, customer.id, [a.id for a in actors]
        with sessions() as db:
            order = DirectSale(key=uuid4(), customer_id=cid, amount=150000, method="cash",
                months=3, first_due=local_day()+timedelta(days=30), expected_total=600000,
                lines=[dict(description="Ortodoncia", price=600000, quantity100=100)])
            sale = direct(order, db.get(UserModel, users[0]), db)
        yield sessions, tid, users, sale["id"]
    finally:
        engine.dispose()


def wait_for_blocked_writer(db, future):
    # Observe the actual wait, never infer contention from a slow worker.
    deadline = monotonic() + 5
    while not future.done() and monotonic() < deadline:
        if db.scalar(text("SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted "
                          "AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))")):
            return
        sleep(.01)
    if future.done():
        future.result()
    pytest.fail("The competing transaction did not wait for the register")


def test_correction_during_payment(register):
    sessions, tenant, actors, sale = register
    day = local_day()
    with sessions() as db:
        amounts = snapshot(db, tenant, day)
        first = CashCount(day=day, counted=140000, expected=amounts, revision=0)
        close_register(first, db.get(UserModel, actors[0]), db)
    correction = CashCount(day=day, counted=150000, expected=amounts, revision=1,
                           correction_reason="conteo")

    def correct():
        with sessions() as other:
            return close_register(correction, other.get(UserModel, actors[1]), other)

    # Hold a payment after the receipt is written, before committing. A correction
    # based on the old totals must wait, then ask the operator to refresh.
    with ThreadPoolExecutor(max_workers=1) as pool, sessions() as db:
        collect(db, db.get(UserModel, actors[0]), sale, Abono(
            key=uuid4(), expected_balance=450000, amount=150000, method="cash"))
        future = pool.submit(correct)
        wait_for_blocked_writer(db, future)
        db.commit()
        with pytest.raises(HTTPException) as conflict:
            future.result(timeout=5)
        assert conflict.value.status_code == 409
        updated = snapshot(db, tenant, day)
        assert updated['cash'] == 300000 and updated['receipts'] == 2
        refreshed = CashCount(day=day, counted=300000, expected=updated, revision=1)
        assert close_register(refreshed, db.get(UserModel, actors[1]), db)['difference'] == 0


@pytest.mark.parametrize("retry", [True, False])
def test_two_cashiers_one_balance(register, retry):
    sessions, tenant, actors, sale = register
    barrier = Barrier(2)
    key = uuid4()

    def charge(actor):
        with sessions() as db:
            user = db.get(UserModel, actor)
            request = Abono(key=key if retry else uuid4(), method="cash",
                            expected_balance=450000, amount=150000)
            barrier.wait(timeout=5)
            try:
                return pay(sale, request, user, db)["balance"]
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(charge, actors))
    assert results == ([300000, 300000] if retry else [409, 300000])
    with sessions() as db:
        rows = db.query(CommercePayment).filter_by(tenant_id=tenant).all()
        assert len(rows) == len({p.number for p in rows}) == 2
        assert sum(p.amount for p in rows) == 300000


def test_competing_corrections_keep_original(register):
    sessions, tenant, actors, _ = register
    day = local_day()
    with sessions() as db:
        amounts = snapshot(db, tenant, day)
        first = CashCount(day=day, counted=0, expected=amounts, revision=0)
        original = close_register(first, db.get(UserModel, actors[0]), db)
    barrier = Barrier(2)

    def correct(actor):
        with sessions() as db:
            user = db.get(UserModel, actor)
            correction = CashCount(day=day, counted=150000, expected=amounts, revision=1,
                                   correction_reason="captura")
            barrier.wait(timeout=5)
            try:
                return close_register(correction, user, db)["revision"]
            except HTTPException as exc:
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(correct, actors)) == [2, 409]
    with sessions() as db:
        latest, previous = history(db, tenant)
        assert previous == original
        assert latest["difference"] == 0 and latest["correction_reason"] == "captura"


def test_rolled_back_payment_does_not_consume_receipt(register):
    sessions, tenant, actors, sale = register
    request = Abono(key=uuid4(), method="card", expected_balance=450000, amount=150000)
    with sessions() as db:
        collect(db, db.get(UserModel, actors[0]), sale, request)
        db.rollback()
    with sessions() as db:
        assert snapshot(db, tenant, local_day())["receipts"] == 1
        paid = pay(sale, request, db.get(UserModel, actors[1]), db)
        assert [p["number"] for p in paid["payments"]] == ["REC-000001", "REC-000002"]
        assert paid["balance"] == 300000


def test_sale_waits_for_close_in_its_own_business_only(register):
    sessions, tenant, actors, _ = register
    day = local_day()
    with sessions.begin() as db:
        tag = uuid4().hex[:12]
        other = TenantModel(name="Otro", slug="other-" + tag, is_active=True)
        db.add(other)
        db.flush()
        owner = UserModel(tenant_id=other.id, email=tag+"@example.invalid",
                          full_name="Otro", role="OWNER_ADMIN", password_hash="unused", is_active=True)
        db.add(owner)
        db.flush()
        other_user = owner.id

    def sell(actor):
        with sessions() as db:
            order = DirectSale(key=uuid4(), customer_id=None, amount=10000, method="cash",
                               months=0, expected_total=10000,
                               lines=[dict(description="Servicio", price=10000, quantity100=100)])
            return direct(order, db.get(UserModel, actor), db)

    with ThreadPoolExecutor(max_workers=2) as pool, sessions() as db:
        amounts = snapshot(db, tenant, day)
        request = CashCount(day=day, counted=150000, expected=amounts, revision=0)
        saved = save_close(db, db.get(UserModel, actors[0]), request)
        same = pool.submit(sell, actors[1])
        wait_for_blocked_writer(db, same)
        assert pool.submit(sell, other_user).result(timeout=5)["balance"] == 0
        db.commit()
        assert same.result(timeout=5)["balance"] == 0
        assert history(db, tenant) == [saved]
        assert saved["amounts"]["cash"] == 150000
        assert snapshot(db, tenant, day)["cash"] == 160000


def test_team_calendar_locks_empty_interval_before_insert(register):
    """Two receptionists try overlapping starts for different clients on one calendar."""
    from models import CalendarSettingsModel, InteractionModel
    from schemas.core_crm import CalendarActivityCreateRequest
    from services.team_calendar import acquire, reserve
    from core.utils import parse_optional_datetime_utc

    sessions, tenant, actors, _ = register
    with sessions.begin() as db:
        db.add(CalendarSettingsModel(tenant_id=tenant, revision=1, provider_ids=actors,
            week=[dict(open=True, start=540, end=1080)]*7))
        customer = db.query(CustomerModel).filter_by(tenant_id=tenant).one()
        cid = customer.id
        second = CustomerModel(tenant_id=tenant, customer_number="CUST-00002", first_name="Otra",
            last_name="Demo", full_legal_name="Otra Demo", phone_primary="5550000001",
            phone_primary_normalized="5550000001", status="ACTIVE", owner_user_id=actors[0],
            created_by_user_id=actors[0])
        db.add(second)
        db.flush()
        cid2 = second.id

    def book(db, contact, clock):
        request = CalendarActivityCreateRequest(customer_id=contact, activity_type="MEETING",
            assigned_user_id=actors[0], duration_minutes=30, scheduled_at="2032-05-10T"+clock)
        at = parse_optional_datetime_utc(request.scheduled_at)
        row = acquire(db, tenant)
        booking = reserve(db, tenant, row, at, request, customer=db.get(CustomerModel, contact))
        db.add(InteractionModel(tenant_id=tenant, customer_id=contact, created_by_user_id=actors[1],
            interaction_type="MEETING", next_follow_up_type="MEETING", content="Test",
            next_follow_up_at=at, **booking))
        db.flush()

    def competing():
        with sessions.begin() as other:
            book(other, cid2, "10:00")

    with ThreadPoolExecutor(max_workers=1) as pool, sessions() as db:
        book(db, cid, "10:15")
        future = pool.submit(competing)
        wait_for_blocked_writer(db, future)
        db.commit()
        with pytest.raises(HTTPException) as err:
            future.result(timeout=5)
        assert err.value.status_code == 409
        assert db.query(InteractionModel).filter_by(tenant_id=tenant, assigned_user_id=actors[0]).count() == 1


def test_postgres_owner_insights_share_commercial_metrics(register):
    from datetime import datetime, timezone
    from decimal import Decimal
    from models import CommerceQuoteModel, CommerceSale
    from services.business_insights import BusinessQuestion, business_answer
    from services.sales import sales_summary

    sessions, tenant, actors, sale = register
    with sessions() as db:
        record = db.get(CommerceSale, sale)
        db.add(CommerceQuoteModel(tenant_id=tenant, customer_id=record.customer_id,
                                  quote_number="COT-PG", status="closed_won", total_amount=Decimal("95.09")))
        db.flush()
        now = record.created_at.astimezone(timezone.utc)
        def metric(intent):
            return business_answer(db, tenant, BusinessQuestion(intent=intent), now)

        sold, paid = metric("sales_mtd"), metric("receipts_mtd")
        summary = sales_summary(db, tenant, now)
        assert sold.amount_cents == sold.ticket_cents == summary["sold_month"] == 600000
        assert paid.amount_cents == summary["received_month"] == 150000
        assert paid.prior_sales_cents == 0 and paid.count == 1
        assert metric("total_customers").count == 1
        pending = metric("accepted_unconverted")
        assert pending.amount_cents == 9509 and pending.references == ["COT-PG"]


def test_owner_review_and_atomic_daily_allowance(register):
    from datetime import datetime, timezone
    from services.business_insights import BusinessQuestion, business_answer
    from services.commercial_advice import reserve
    sessions, tenant, actors, sale = register
    now=datetime.now(timezone.utc)
    with sessions() as db:
        report=business_answer(db,tenant,BusinessQuestion(intent="overview"),now)
        assert report.figures["balance_cents"]==450000
        assert report.figures["sales_cents"]==600000
        assert business_answer(db,tenant,BusinessQuestion(intent="team"),now).figures["activity_groups"]>=1
        for i in range(19):
            assert reserve(db,tenant,now)==i+1
    barrier=Barrier(2)
    def compete():
        with sessions() as db:
            barrier.wait(timeout=8)
            return reserve(db,tenant,now)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=[pool.submit(compete) for _ in range(2)]
        assert {f.result(timeout=15) for f in results}=={20,None}


def test_postgres_daily_brief_uses_the_register_and_my_day(register):
    from services.daily_brief import daily_brief

    sessions, tenant, actors, sale = register
    with sessions() as db:
        owner = db.get(UserModel, actors[0])
        report = daily_brief(db, owner, ["CORE", "COMMERCE"], "es")
        assert report.sales_today == report.sales_month == 600000
        assert report.receipts_today == report.receipts_month == 150000
        assert report.balance == 450000 and report.overdue == 0
        assert report.accepted == 0 and not report.actions


def test_postgres_contact_plan_follows_only_unsold_quotes(register):
    from models import CommerceQuoteModel, CommerceSale
    from services.contact_guidance import ContactQuestion, contact_plan

    sessions, tenant, actors, sale = register
    with sessions() as db:
        owner = db.get(UserModel, actors[0])
        question = ContactQuestion(intent="contact_plan", locale="en")
        def contacts():
            return contact_plan(db, owner, ["CORE", "COMMERCE"], question).items
        assert not contacts()
        cid = db.get(CommerceSale, sale).customer_id
        db.add(CommerceQuoteModel(tenant_id=tenant, customer_id=cid, quote_number="COT-PLAN",
                                  status="closed_won", total_amount=125))
        db.flush()
        items = contacts()
        assert len(items) == 1 and items[0].id == cid and "COT-PLAN" in items[0].evidence
        assert "COT-PLAN" not in items[0].draft


def test_wa_review_one_message_on_concurrent_delivery_and_link(register, monkeypatch):
    """Exercise real PostgreSQL conflict handling and owner confirmation races."""
    import json
    from datetime import datetime, timezone
    from models import InboxMessage, TenantModuleModel, WhatsAppInboxEvent
    from routers.wa_inbox import webhook, link, Link

    sessions, tenant, actors, _ = register
    monkeypatch.setenv("WA_INBOX_ENABLED", "true")
    monkeypatch.setenv("WA_INBOX_APP_SECRET", "fixture-inbox-secret-only-12345")
    monkeypatch.setenv("WA_INBOX_VERIFY_TOKEN", "verification-for-fixtures-only")
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([
        dict(tenant_id=tenant, waba_id="123456", phone_id="654321")]))
    monkeypatch.delenv("WA_PILOT_ENABLED", raising=False)
    with sessions.begin() as db:
        db.add(TenantModuleModel(tenant_id=tenant, module_code="CORE", is_enabled=True))
        customer = db.query(CustomerModel).filter_by(tenant_id=tenant).one()
        data = Link(kind="customer", contact_id=customer.id, code=customer.customer_number, confirm=True)
    value = dict(messaging_product="whatsapp", metadata=dict(phone_number_id="654321"), messages=[
        dict(id="wamid."+uuid4().hex, type="text", timestamp=str(int(datetime.now(timezone.utc).timestamp())),
             from_user_id="MX.TEST-12345", text={"body": "Test"})])
    event = dict(entry=[dict(id="123456", changes=[dict(field="messages", value=value)])])
    barrier = Barrier(2)

    def receive(_):
        with sessions() as db:
            barrier.wait(timeout=5)
            return webhook(event, db)

    def confirm(_):
        with sessions() as db:
            user = db.get(UserModel, actors[0])
            barrier.wait(timeout=5)
            return link(event_id, data, user, db)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(receive, range(2))) == [{"ok": True}] * 2
        with sessions() as db:
            event_id = db.query(WhatsAppInboxEvent).filter_by(tenant_id=tenant).one().id
        a, b = pool.map(confirm, range(2))
        assert a == b
    with sessions() as db:
        assert db.query(InboxMessage).filter_by(tenant_id=tenant, thread_id=a["id"]).count() == 1
        original = db.query(InboxMessage).filter_by(tenant_id=tenant, thread_id=a["id"]).one().id

    # Two approved operators responding to the same reviewed message share one reservation.
    from services import wa_replies
    from routers.wa_inbox import ReplyText
    from models import WhatsAppInboxReply
    calls = []
    monkeypatch.setenv("WA_INBOX_SEND", "true")
    monkeypatch.setenv("WA_INBOX_GRAPH_VERSION", "v27.0")
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([
        dict(tenant_id=tenant, waba_id="123456", phone_id="654321", operators=actors,
             token="fixture-token", consenting_peers=["MX.TEST-12345"])]))

    def provider(cfg, payload):
        calls.append(payload)
        return "accepted", "wamid." + uuid4().hex, None

    monkeypatch.setattr(wa_replies, "submit", provider)

    def respond(uid):
        with sessions() as db:
            user = db.get(UserModel, uid)
            request = ReplyText(reply_to=original, last_id=original, body="Hello", confirm=True)
            barrier.wait(timeout=5)
            try:
                return wa_replies.send(db, user, a["id"], request)["state"]
            except HTTPException as exc:
                return str(exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(respond, actors)) == ["409", "accepted"]
    assert len(calls) == 1 and calls[0]["recipient"] == "MX.TEST-12345"
    with sessions() as db:
        assert db.query(WhatsAppInboxReply).filter_by(tenant_id=tenant).count() == 1
        assert db.query(InboxMessage).filter_by(tenant_id=tenant, thread_id=a["id"]).count() == 2

    # A proactive reminder has its own reservation, even after a regular reply.
    from models import InteractionModel
    from routers.wa_inbox import AppointmentConsent, AppointmentReminder
    from services import wa_appointments
    monkeypatch.setenv("WA_INBOX_REMINDERS", "true")
    monkeypatch.setenv("WA_INBOX_SENDERS", json.dumps([
        dict(tenant_id=tenant, waba_id="123456", phone_id="654321", operators=[actors[0]],
             token="fixture-token", consenting_peers=["MX.TEST-12345"], appointment_templates=["45678"])]))
    with sessions() as db:
        user = db.get(UserModel, actors[0])
        latest = db.query(InboxMessage).filter_by(tenant_id=tenant).order_by(InboxMessage.id.desc()).first()
        snapshot = dict(reply_to=original, last_id=latest.id, confirm=True)
        grant = AppointmentConsent(**snapshot, scope="appointment_reminders", granted_on="2026-01-01",
                                   source="signed", reference="DEMO-44")
        wa_appointments.record(db, user, a["id"], grant)
        booking = InteractionModel(tenant_id=tenant, customer_id=data.contact_id, interaction_type="MEETING",
                                   next_follow_up_type="MEETING", outcome="FOLLOW_UP_REQUIRED",
                                   next_follow_up_at=datetime.now(timezone.utc) + timedelta(days=1),
                                   content="Test", created_by_user_id=actors[0])
        db.add(booking)
        db.commit()
        request = AppointmentReminder(**snapshot, template_id="45678", revision="a"*64,
                                      appointment_id=booking.id, scheduled_at=wa_appointments.slot(booking)["scheduled_at"])

    def catalog(cfg):
        barrier.wait(timeout=5)
        return {"45678": dict(id="45678", revision="a"*64, name="cita", language="es_MX",
                              body="Cita el {{1}} a las {{2}}.")}

    monkeypatch.setattr(wa_appointments, "catalog", catalog)

    def remind(_):
        with sessions() as db:
            try:
                return wa_appointments.send(db, db.get(UserModel, actors[0]), a["id"], request)["state"]
            except HTTPException as exc:
                return str(exc.status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(remind, actors)) == ["409", "accepted"]
    assert len(calls) == 2 and calls[-1]["type"] == "template"
    with sessions() as db:
        assert db.query(WhatsAppInboxReply).filter_by(tenant_id=tenant).count() == 2


def test_shared_inbox_concurrent_assignment_and_reads(register):
    from fastapi import Response
    from models import InboxMessage, InboxRead
    from routers.inbox import Assignment, Entry, Read, append, assign, detail, mark_read, summary

    sessions, tenant, actors, _ = register
    with sessions() as db:
        cid = db.query(CustomerModel).filter_by(tenant_id=tenant).one().id
        for _ in range(2):
            data = Entry(kind="customer", contact_id=cid, channel="email", direction="incoming",
                         body="Test", request_key=uuid4())
            thread = append(data, db.get(UserModel, actors[0]), db)["id"]
        ids = [m.id for m in db.query(InboxMessage).filter_by(tenant_id=tenant).order_by(InboxMessage.id)]
    barrier = Barrier(2)

    def claim(actor):
        with sessions() as db:
            user = db.get(UserModel, actor)
            barrier.wait(timeout=5)
            try:
                assign(thread, Assignment(assigned_user_id=actor, revision=0), user, db)
                return 200
            except HTTPException as exc:
                return exc.status_code

    def read(mid):
        with sessions() as db:
            user = db.get(UserModel, actors[0])
            barrier.wait(timeout=5)
            return mark_read(thread, Read(last_id=mid), user, db)["id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, actors)) == [200, 409]
        assert list(pool.map(read, ids)) == [thread, thread]
    with sessions() as db:
        assert db.get(InboxRead, (tenant, thread, actors[0])).through_id == ids[-1]
        user = db.get(UserModel, actors[1])
        assert summary(Response(), thread, user, db)["thread_latest"] == ids[-1]
        view = detail(thread, Response(), None, user, db)
        assert view["assigned_user_id"] in actors and view["revision"] == 1
        assert view["unread"] == 2 and view["waiting_since"]


def test_remembered_sender_concurrent_retries(register, monkeypatch):
    import json
    import time
    from models import InboxMessage, TenantModuleModel, WhatsAppInboxEvent
    from routers.wa_inbox import webhook, link, Link

    sessions, tenant, actors, _ = register
    monkeypatch.setenv("WA_INBOX_ENABLED", "true")
    monkeypatch.setenv("WA_INBOX_APP_SECRET", "fixture-inbox-secret-only-12345")
    monkeypatch.setenv("WA_INBOX_VERIFY_TOKEN", "verification-for-fixtures-only")
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([
        dict(tenant_id=tenant, waba_id="123456", phone_id="654321")]))
    monkeypatch.delenv("WA_PILOT_ENABLED", raising=False)

    def payload():
        msg = {"from": "525550000000", "type": "text", "timestamp": str(int(time.time())),
               "id": "wamid."+uuid4().hex, "text": {"body": "Hello"}}
        value = dict(messaging_product="whatsapp", metadata=dict(phone_number_id="654321"), messages=[msg])
        return dict(entry=[dict(id="123456", changes=[dict(field="messages", value=value)])])

    with sessions.begin() as db:
        db.add(TenantModuleModel(tenant_id=tenant, module_code="CORE", is_enabled=True))
        customer = db.query(CustomerModel).filter_by(tenant_id=tenant).one()
        data = Link(kind="customer", contact_id=customer.id, code=customer.customer_number,
                    confirm=True, remember=True)
    with sessions() as db:
        webhook(payload(), db)
        event_id = db.query(WhatsAppInboxEvent).filter_by(tenant_id=tenant).one().id
        tid = link(event_id, data, db.get(UserModel, actors[0]), db)["id"]

    barrier = Barrier(3)

    def receive(event):
        with sessions() as db:
            barrier.wait(timeout=5)
            return webhook(event, db)

    event = payload()
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(receive, [event, event, payload()])) == [{"ok": True}]*3
    with sessions() as db:
        assert db.query(InboxMessage).filter_by(tenant_id=tenant, thread_id=tid).count() == 3
        assert db.query(WhatsAppInboxEvent).filter_by(tenant_id=tenant, auto_linked=True).count() == 2


def test_private_whatsapp_chat_deduplicates_each_position(register, monkeypatch):
    """Two tabs submit the same private transcript. A new position permits another send."""
    import json
    from models import WhatsAppInboxEvent, WhatsAppPendingReply
    from routers.wa_inbox import PendingText, private_reply, scope_key
    from services import wa_replies

    sessions, tenant, actors, _ = register
    pair, phone = ("123456", "654321"), "14155550123"
    with sessions.begin() as db:
        email = db.get(UserModel, actors[0]).email
        row = WhatsAppInboxEvent(tenant_id=tenant, binding=scope_key(pair), phone=phone,
            provider_id="wamid."+uuid4().hex, body="Test", created=wa_replies.now())
        db.add(row)
        db.flush()
        eid = row.id
    monkeypatch.setenv("WA_INBOX_ENABLED", "true")
    monkeypatch.setenv("WA_INBOX_APP_SECRET", "fixture-inbox-secret-only-12345")
    monkeypatch.setenv("WA_INBOX_VERIFY_TOKEN", "verification-for-fixtures-only")
    monkeypatch.setenv("WA_INBOX_BINDINGS", json.dumps([dict(tenant_id=tenant, waba_id=pair[0],
        phone_id=pair[1], test_senders=[phone], reply_operator=email, reply_to=[phone])]))
    monkeypatch.setenv("WA_INBOX_SEND", "true")
    monkeypatch.setenv("WA_INBOX_REPLY_TOKEN", "reply-token-for-fixtures-only")
    monkeypatch.setenv("WA_INBOX_GRAPH_VERSION", "v27.0")
    calls = []

    def submit(cfg, payload):
        calls.append(payload["text"]["body"])
        return "accepted", "wamid."+uuid4().hex, None

    monkeypatch.setattr(wa_replies, "submit", submit)
    barrier = Barrier(2)

    def attempt(data):
        with sessions() as db:
            user = db.get(UserModel, actors[0])
            barrier.wait(timeout=5)
            try:
                return private_reply(eid, data, user, db)["state"]
            except HTTPException as exc:
                return str(exc.status_code)

    previous = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for body in ("Hello", "One more"):
            data = PendingText(body=body, confirm=True, history=dict(event_ids=[eid], last_reply=previous))
            assert sorted(pool.map(attempt, [data, data])) == ["409", "accepted"]
            with sessions() as db:
                previous = db.query(WhatsAppPendingReply.id).filter_by(
                    tenant_id=tenant, event_id=eid, previous=previous).one().id
    assert calls == ["Hello", "One more"]


def test_single_remaining_seat_is_serialized(register):
    from models import TenantSubscription
    from services.subscriptions import require_seat
    sessions,tid,_,_ = register
    with sessions.begin() as db:
        db.add(TenantSubscription(tenant_id=tid,seat_limit=3,status="active",revision=1))

    def compete():
        with sessions.begin() as db:
            require_seat(db,tid)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with sessions.begin() as db:
            require_seat(db,tid)
            db.add(UserModel(tenant_id=tid,email=f"{uuid4().hex}@example.invalid",role="SALES_AGENT",
                             password_hash="unused",is_active=True))
            db.flush()
            future = pool.submit(compete)
            wait_for_blocked_writer(db,future)
        with pytest.raises(HTTPException) as conflict:
            future.result()
        assert conflict.value.status_code == 409
