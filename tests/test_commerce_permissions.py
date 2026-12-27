"""SEG-01. Synthetic stores and distinct signed-in users on the disposable test DB."""
import json

from models import AuditLogModel, TenantModuleModel, UserModel
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from tests.test_commerce_sales import BASE, direct_data

CLOSE = BASE + "/cash-close"
HISTORY = CLOSE + "/history"
EXPORT = BASE + "/catalog/file?kind=export"


def test_same_day_two_stores_and_four_team_roles(d1_env):
    # Reuse the fixture's test password but give every operator an independent session.
    with d1_env["SessionLocal"]() as db:
        owner = db.get(UserModel, d1_env["u_a"])
        for role in ("SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER"):
            db.add(UserModel(tenant_id=owner.tenant_id, role=role, full_name=role,
                             email=role.lower()+"@tallernorte.mx", password_hash=owner.password_hash))
        db.commit()

    a, ah = _login("ventas@tallernorte.mx")
    b, bh = _login("ventas@clinicasur.mx")
    sales, sh = _login("sales_agent@tallernorte.mx")
    credit, ch = _login("credit_advisor@tallernorte.mx")
    ops, oh = _login("operations_officer@tallernorte.mx")
    # Both stores issue the same local folio, but the receipt and method belong to each store.
    assert sales.post(BASE+"/sales", headers=sh, json=direct_data()).status_code == 403
    first = credit.post(BASE+"/sales", headers=ch, json=direct_data())
    second = b.post(BASE+"/sales", headers=bh, json=dict(direct_data(), method="card"))
    assert first.status_code == second.status_code == 200
    assert first.json()["number"] == second.json()["number"]
    receipt = BASE + "/payments/" + str(first.json()["payments"][0]["id"]) + "/pdf"
    assert sales.get(receipt).content.startswith(b"%PDF")
    assert b.get(receipt).status_code == 404
    assert a.get(EXPORT).status_code == 200
    for client in (credit, ops, sales):
        assert client.get(EXPORT).status_code == 403

    view = ops.get(CLOSE).json()
    other = b.get(CLOSE).json()
    assert view["amounts"]["cash"] == other["amounts"]["card"] == 145000
    assert view["amounts"]["card"] == other["amounts"]["cash"] == 0
    payload = dict(day=view["day"], expected=view["amounts"], revision=0, counted=144000)
    assert sales.get(CLOSE).status_code == sales.get(HISTORY).status_code == 403
    assert sales.post(CLOSE, headers=sh, json=payload).status_code == 403
    assert a.get(HISTORY).json() == []

    initial = ops.post(CLOSE, headers=oh, json=payload).json()
    assert initial["actor"] == "OPERATIONS_OFFICER" and initial["difference"] == -1000
    correction = dict(payload, counted=145000, revision=1, correction_reason="conteo")
    assert sales.post(CLOSE, headers=sh, json=correction).status_code == 403
    final = a.post(CLOSE, headers=ah, json=correction).json()
    assert final["difference"] == 0 and final["revision"] == 2
    assert credit.get(HISTORY).json() == [final, initial]
    assert b.get(HISTORY).json() == [] and b.get(CLOSE).json() == other
    with d1_env["SessionLocal"]() as db:
        events = db.query(AuditLogModel).filter_by(event_type="COMMERCE_CASH_CLOSED").order_by(AuditLogModel.id).all()
        assert [(e.tenant_id, e.actor_role) for e in events] == [
            (d1_env["t_a"], "OPERATIONS_OFFICER"), (d1_env["t_a"], "OWNER_ADMIN")]
        assert json.loads(events[-1].details_json)["previous_close_id"] == str(initial["id"])


def test_existing_session_tracks_permissions_without_losing_history(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    other, _ = _login("ventas@clinicasur.mx")
    day = c.get(CLOSE).json()
    post = dict(day=day["day"], expected=day["amounts"], revision=0, counted=0)
    saved = c.post(CLOSE, headers=h, json=post)
    assert saved.status_code == 200

    def set_access(role, enabled):
        with d1_env["SessionLocal"]() as db:
            db.get(UserModel, d1_env["u_a"]).role = role
            db.query(TenantModuleModel).filter_by(
                tenant_id=d1_env["t_a"], module_code="COMMERCE").one().is_enabled = enabled
            db.commit()

    set_access("SALES_AGENT", True)
    assert c.get(HISTORY).status_code == 403
    assert c.get(BASE+"/sales").status_code == 200
    set_access("OWNER_ADMIN", False)
    for path in (HISTORY, CLOSE, BASE+"/sales", EXPORT):
        assert c.get(path).status_code == 403
    assert other.get(HISTORY).json() == []
    set_access("OWNER_ADMIN", True)
    assert c.get(HISTORY).json() == [saved.json()]


def test_quote_internal_notes_belong_to_one_business(d1_env):
    from tests.test_commerce_sales import accepted

    a, _, path, _ = accepted(d1_env)
    b, _ = _login("ventas@clinicasur.mx")
    assert a.get(path).json()["notes"] == "PRIVADO"
    profile = a.get(f"/api/directory/customer/{d1_env['cust_a_id']}")
    assert profile.status_code == 200
    assert profile.json()["quotes"] and "PRIVADO" not in profile.text
    assert b.get(path).status_code == 404
    for url in (BASE+"/quotes", "/api/directory", "/api/daily-queue"):
        view = b.get(url)
        assert view.status_code == 200 and "PRIVADO" not in view.text


def test_owner_changes_team_access_on_an_open_session(d1_env):
    from uuid import uuid4

    from services.sales import local_day

    owner, headers = _login("ventas@tallernorte.mx")
    with d1_env["SessionLocal"]() as db:
        employee = UserModel(tenant_id=d1_env["t_a"], role="OPERATIONS_OFFICER",
                             full_name="Caja", email="caja@tallernorte.mx",
                             password_hash=db.get(UserModel, d1_env["u_a"]).password_hash)
        db.add(employee)
        db.commit()
        employee_id = employee.id
    staff, sh = _login("caja@tallernorte.mx")
    team = "/api/admin/users"
    audit = "/api/admin/audit-logs"
    path = f"{team}/{employee_id}"
    data = dict(direct_data(d1_env["cust_a_id"]), months=2, first_due=local_day().isoformat(), amount=45000)
    sale = owner.post(BASE + "/sales", headers=headers, json=data).json()
    pay = BASE + f"/sales/{sale['id']}/payments"
    payment = dict(key=str(uuid4()), method="card", amount=50000, expected_balance=100000)
    assert staff.get(CLOSE).status_code == 200
    for role in ("CREDIT_ADVISOR", "SALES_AGENT"):
        assert owner.patch(path, headers=headers, json={"role": role}).status_code == 200
        assert staff.get(team).status_code == staff.get(audit).status_code == 403
        assert staff.patch(path, headers=sh, json={"role": "OWNER_ADMIN"}).status_code == 403
        assert staff.get(EXPORT).status_code == 403
    assert staff.get(CLOSE).status_code == 403
    assert staff.post(pay, headers=sh, json=payment).status_code == 403
    assert owner.patch(path, headers=headers, json={"role": "OPERATIONS_OFFICER"}).status_code == 200
    assert staff.post(pay, headers=sh, json=payment).json()["balance"] == 50000
    assert owner.patch(path, headers=headers, json={"is_active": False}).status_code == 200
    assert staff.get(CLOSE).status_code == 401
    assert owner.patch(path, headers=headers, json={"is_active": True}).status_code == 200
    assert staff.get(CLOSE).status_code == 401
    fresh, _ = _login("caja@tallernorte.mx")
    assert fresh.get(CLOSE).status_code == 200
    logs = owner.get(audit).json()
    assert any(row["event_type"] == "RBAC_ACCESS_DENIED" and row["actor_user_id"] == employee_id
               and row["details"]["actual"] == "SALES_AGENT" for row in logs)
    with d1_env["SessionLocal"]() as db:
        assert db.query(AuditLogModel).filter_by(event_type="COMMERCE_PAYMENT_RECORDED",
                                                actor_user_id=employee_id).count() == 1


def test_audit_filters_new_and_historical_details_without_rewriting_rows(d1_env):
    from services.audit import record_audit_event

    sentinel = "synthetic-private-value"
    original = json.dumps({"email": sentinel, "reference": sentinel, "count": "7"})
    with d1_env["SessionLocal"]() as db:
        actor = db.get(UserModel, d1_env["u_a"])
        db.add(AuditLogModel(scope="TENANT", tenant_id=actor.tenant_id, event_type="TEST_LEGACY",
                             resource_type="test", outcome="SUCCESS", details_json=original))
        record_audit_event(db, "TEST_NEW", "test", "SUCCESS", actor=actor,
                           details=dict(reason=sentinel, origin=sentinel, count=7), commit=False)
        db.commit()
        assert sentinel not in db.query(AuditLogModel).filter_by(event_type="TEST_NEW").one().details_json
    owner, _ = _login("ventas@tallernorte.mx")
    result = owner.get("/api/admin/audit-logs")
    assert result.status_code == 200 and sentinel not in result.text
    assert next(r for r in result.json() if r["event_type"] == "TEST_LEGACY")["details"] == {"count": "7"}
    with d1_env["SessionLocal"]() as db:
        assert db.query(AuditLogModel).filter_by(event_type="TEST_LEGACY").one().details_json == original
