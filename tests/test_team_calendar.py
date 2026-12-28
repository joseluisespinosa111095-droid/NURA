"""Configured team calendar path, with isolated synthetic tenants."""
from tests.test_core_daily_queue import dq_env, dq_template_db, _login
from models import InteractionModel, UserModel

API = "/api/leads/calendar"
SETTINGS = API + "/settings"
DAY = "2032-05-10"


def setup(env):
    c,h = _login("owner@tenantc.com")
    with env["SessionLocal"].begin() as db:
        user = db.get(UserModel, env["u_c"])
        other = UserModel(tenant_id=user.tenant_id, email="staff@tenantc.com", full_name="Equipo B",
                          password_hash=user.password_hash, role="SALES_AGENT", is_active=True)
        db.add(other)
        db.flush()
        second = other.id
    week = [dict(open=i<6, start=540, end=1080, pause_start=780, pause_end=840) for i in range(7)]
    settings = dict(week=week, provider_ids=[env["u_c"], second], revision=0)
    return c,h,settings,second


def visit(uid, at, phone, dur=30):
    return dict(activity_type="MEETING", scheduled_at=DAY+"T"+at, assigned_user_id=uid,
                duration_minutes=dur, service_name="Consulta", check_conflicts=False,
                new_lead=dict(first_name="Persona",last_name="Prueba",phone_primary=phone))


def test_exact_fit_two_users_same_team_and_no_overlap(dq_env):
    c,h,settings,second=setup(dq_env)
    first=dq_env["u_c"]
    result=c.post(SETTINGS,json=settings,headers=h)
    assert result.status_code==200, result.text
    one=c.post(API,json=visit(first,"10:15","5511111101"),headers=h)
    assert one.status_code==201,one.text
    with dq_env["SessionLocal"]() as db:
        item=db.get(InteractionModel,one.json()["interaction_id"])
        assert item.assigned_user_id==first and item.duration_minutes==30
    # Neither false check_conflicts nor missing fields can override an actual clash.
    unsafe=visit(first,"10:00","5511111102")
    assert c.post(API,json=unsafe,headers=h).status_code==409
    assert c.get("/api/leads?search=5511111102").json()["total"]==0
    assert c.post(API,json=dict(unsafe,assigned_user_id=None),headers=h).status_code==422
    assert c.post(API,json=dict(unsafe,duration_minutes=15),headers=h).status_code==201
    simultaneous=c.post(API,json=visit(second,"10:15","5511111103"),headers=h)
    assert simultaneous.status_code==201, simultaneous.text
    with dq_env["SessionLocal"]() as db:
        item=db.get(InteractionModel,simultaneous.json()["interaction_id"])
        assert item.assigned_user_id==second and item.created_by_user_id==first
    overlap=visit(second,"10:00","5511111104")
    assert c.post(API,json=overlap,headers=h).status_code==409
    for value in ["09:03","08:45","12:45","13:00","17:45","17:00:01"]:
        response=c.post(API,json=visit(second,value,"5511111104"),headers=h)
        assert response.status_code==422,response.text
    assert c.post(API,json=visit(second,"15:00","5511111104",20),headers=h).status_code==422
    assert c.post(API,json=dict(overlap,scheduled_at="2032-05-16T10:00"),headers=h).status_code==422
    late=visit(second,"17:30","5511111104")
    assert c.post(API,json=late,headers=h).status_code==201
    events=c.get(API+"?month=5&year=2032").json()["events"]
    assert {x["assigned_user_id"] for x in events if x["time"]=="10:15"}=={first,second}
    assert any(x.get("provider_name")=="Equipo B" and x["service_name"]=="Consulta" for x in events)
    assert c.post(SETTINGS,json=dict(settings,revision=1,provider_ids=[first]),headers=h).status_code==409
    reviewed=c.post(SETTINGS,json=dict(settings,revision=1,provider_ids=[first],acknowledge=True),headers=h)
    assert reviewed.status_code==200
    assert c.post(API,json=visit(second,"16:00","5511111109"),headers=h).status_code==422
    assert len(c.get(API+"?month=5&year=2032").json()["events"])==len(events)


def test_permissions_roster_and_isolation(dq_env):
    c,h,settings,second=setup(dq_env)
    staff,sh=_login("staff@tenantc.com")
    assert staff.get(SETTINGS).status_code==403
    assert staff.post(SETTINGS,headers=sh,json=settings).status_code==403
    assert c.post(SETTINGS,json=settings).status_code==403
    assert c.post(SETTINGS,headers=h,json=dict(settings,provider_ids=[dq_env["u_b"]])).status_code==422
    assert c.post(SETTINGS,headers=h,json=dict(settings,provider_ids=[second,second])).status_code==422
    assert c.post(SETTINGS,headers=h,json=dict(settings,week=[dict(open=True,start=541,end=700)]*7)).status_code==422
    assert c.post(SETTINGS,json=settings,headers=h).status_code==200
    assert c.post(SETTINGS,json=settings,headers=h).status_code==409
    assert c.post(API,json=visit(dq_env["u_b"],"15:00","5511111111"),headers=h).status_code==422
    slots=API+"/slots?day="+DAY
    public=staff.get(slots).json()
    assert "users" not in public and "email" not in str(public) and len(public["providers"])==2
    other,_=_login("owner@tenantb.com")
    assert other.get(slots).json()=={"revision":0}
    with dq_env["SessionLocal"].begin() as db:
        db.get(UserModel,second).is_active=False
    assert len(c.get(slots).json()["providers"])==1
    assert c.post(API,json=visit(second,"15:00","5511111111"),headers=h).status_code==409


def test_reschedule_reassign_history_and_client_conflict(dq_env):
    c,h,settings,second=setup(dq_env)
    first=dq_env["u_c"]
    assert c.post(SETTINGS,json=settings,headers=h).status_code==200
    a=c.post(API,json=visit(first,"10:15","5511111122"),headers=h).json()
    b=c.post(API,json=visit(second,"11:30","5511111123"),headers=h).json()
    same=dict(activity_type="MEETING", lead_id=a["lead_id"], scheduled_at=DAY+"T10:00",
              assigned_user_id=second, duration_minutes=30)
    assert c.post(API,json=same,headers=h).status_code==409
    payload=dict(contact_type="lead",contact_id=a["lead_id"],interaction_id=a["interaction_id"],
                 outcome="rescheduled",assigned_user_id=second,next_action_at=DAY+"T11:15")
    assert c.post(API+"/disposition",json=payload,headers=h).status_code==409
    assert c.post(API+"/disposition",json=dict(payload,activity_type="CALL"),headers=h).status_code in (409,422)
    moved=c.post(API+"/disposition",json=dict(payload,next_action_at=DAY+"T10:00"),headers=h)
    assert moved.status_code==200,moved.text
    month=c.get(API+"?month=5&year=2032&include_history=true").json()
    assert any(e["assigned_user_id"]==first and e["time"]=="10:15" for e in month["history"])
    assert any(e["assigned_user_id"]==second and e["time"]=="10:00" for e in month["events"])
    assert c.post(API+"/disposition",json=dict(contact_type="lead",contact_id=b["lead_id"],
        interaction_id=b["interaction_id"],outcome="cancelled"),headers=h).status_code==200
    assert c.post(API,json=visit(second,"11:30","5511111124"),headers=h).status_code==201


def test_activation_protects_existing_unassigned_visits(dq_env):
    c,h,settings,second=setup(dq_env)
    old=visit(second,"10:15","5511111133")
    for field in ("assigned_user_id","duration_minutes","service_name"):
        old.pop(field)
    entry=c.post(API,json=old,headers=h).json()
    review=c.post(SETTINGS,json=settings,headers=h)
    assert review.status_code==409 and review.json()["detail"]["count"]==1
    assert c.post(SETTINGS,json=dict(settings,acknowledge=True),headers=h).status_code==200
    assert c.post(API,json=visit(second,"10:00","5511111134"),headers=h).status_code==409
    payload=dict(contact_type="lead",contact_id=entry["lead_id"],interaction_id=entry["interaction_id"],
                 outcome="rescheduled",assigned_user_id=second,duration_minutes=30,next_action_at=DAY+"T10:15")
    result=c.post(API+"/disposition",json=payload,headers=h)
    assert result.status_code==200,result.text
    assert c.post(API,json=visit(dq_env["u_c"],"10:00","5511111134"),headers=h).status_code==201


def test_customer_conflict_survives_conversion_and_keeps_the_creator(dq_env):
    c,h,settings,second=setup(dq_env)
    first=dq_env["u_c"]
    assert c.post(SETTINGS,json=settings,headers=h).status_code==200
    entry=c.post(API,json=visit(second,"10:15","5511111140"),headers=h).json()
    lead=entry["lead_id"]
    converted=c.post(f"/api/leads/{lead}/convert",json={},headers=h)
    assert converted.status_code==200,converted.text
    cid=converted.json()["customer"]["id"]
    customer=dict(customer_id=cid, activity_type="MEETING", assigned_user_id=first,
                  scheduled_at=DAY+"T10:00",duration_minutes=30)
    assert c.post(API,headers=h,json=customer).status_code==409
    slots=c.get(API+"/slots",params={"day":DAY,"customer_id":cid}).json()["blocks"]
    assert any(b["client"] and b["provider"]==second for b in slots)
    saved=c.post(API,headers=h,json=dict(customer,duration_minutes=15))
    assert saved.status_code==201,saved.text
    found=c.get(f"/api/directory/customer/{cid}").json()["activity"]
    row=next(x for x in found if x["interaction_id"]==entry["interaction_id"])
    assert row["author"]=="Owner Tenant C" and row["provider_name"]=="Equipo B"
    assert row["duration_minutes"]==30 and row["service_name"]=="Consulta"


def test_adopt_previous_lead_only_reminder_in_place(dq_env):
    c,h,settings,second=setup(dq_env)
    lead=c.post("/api/leads",headers=h,json=dict(first_name="Cliente",last_name="Anterior",
        phone_primary="5511111160",next_follow_up_at=DAY+"T11:30",next_follow_up_type="MEETING"))
    assert lead.status_code in (200,201),lead.text
    key=lead.json()["id"]
    assert c.post(SETTINGS,json=dict(settings,acknowledge=True),headers=h).status_code==200
    assert c.post(API,json=visit(second,"11:15","5511111161"),headers=h).status_code==409
    result=c.post(API+"/disposition",headers=h,json=dict(contact_type="lead",contact_id=key,
        outcome="rescheduled",assigned_user_id=second,duration_minutes=30,next_action_at=DAY+"T11:30"))
    assert result.status_code==200,result.text
    assert c.post(API,json=visit(dq_env["u_c"],"11:30","5511111161"),headers=h).status_code==201


def test_booking_audit_distinguishes_operator_from_provider(dq_env):
    from models import AuditLogModel

    owner, headers, settings, second = setup(dq_env)
    first = dq_env["u_c"]
    staff, sh = _login("staff@tenantc.com")
    other, _ = _login("owner@tenantb.com")
    audit = "/api/admin/audit-logs"
    assert owner.post(SETTINGS, json=settings, headers=headers).status_code == 200
    secret = "private-test-detail"
    data = dict(visit(first, "10:15", "5511111191"), service_name=secret, notes=secret)
    result = staff.post(API, json=data, headers=sh)
    assert result.status_code == 201, result.text
    created = result.json()
    change = dict(contact_type="lead", contact_id=created["lead_id"],
                  interaction_id=created["interaction_id"], outcome="rescheduled",
                  assigned_user_id=second, duration_minutes=45, next_action_at=DAY+"T11:30",
                  note=secret)
    moved = owner.post(API+"/disposition", json=change, headers=headers)
    assert moved.status_code == 200, moved.text
    assert staff.get(audit).status_code == 403
    assert not any(row["event_type"].startswith("CALENDAR_") for row in other.get(audit).json())
    logs = owner.get(audit)
    assert logs.status_code == 200 and secret not in logs.text
    events = {row["event_type"]: row for row in logs.json()}
    config = events["CALENDAR_SETTINGS_UPDATED"]["details"]
    assert config["provider_count"] == "2" and config["review_count"] == "0"
    before = events["CALENDAR_ACTIVITY_SCHEDULED"]
    after = events["CALENDAR_ACTIVITY_DISPOSITION"]
    assert (before["actor_user_id"], after["actor_user_id"]) == (second, first)
    start, end = before["details"], after["details"]
    assert start["interaction_id"] == end["previous_interaction_id"] == str(created["interaction_id"])
    assert end["interaction_id"] == str(moved.json()["interaction_id"])
    assert start["assigned_user_id"] == end["previous_assigned_user_id"] == str(first)
    assert end["assigned_user_id"] == str(second)
    assert (start["duration_minutes"], end["duration_minutes"]) == ("30", "45")
    with dq_env["SessionLocal"]() as db:
        for event in (before, after):
            raw = db.get(AuditLogModel, event["id"]).details_json
            assert all(value not in raw for value in (secret, "5511111191", "Persona", "Equipo B"))


def test_disabled_staff_session_cannot_read_or_write_calendar(dq_env):
    owner, headers, settings, second = setup(dq_env)
    staff, _ = _login("staff@tenantc.com")
    writer, writer_headers = _login("staff@tenantc.com")
    path = f"/api/admin/users/{second}"
    slots = API + "/slots?day=" + DAY
    assert owner.post(SETTINGS, json=settings, headers=headers).status_code == 200
    assert staff.get(slots).status_code == 200
    assert owner.post(API, json=visit(second, "11:30", "5511111192"), headers=headers).status_code == 201
    assert owner.patch(path, json={"is_active": False}, headers=headers).status_code == 200
    assert staff.get(slots).status_code == 401
    assert writer.post(API, json=visit(dq_env["u_c"], "11:30", "5511111193"), headers=writer_headers).status_code == 401
    assert owner.post(API, json=visit(second, "12:00", "5511111194"), headers=headers).status_code == 409
    assert owner.patch(path, json={"is_active": True}, headers=headers).status_code == 200
    assert staff.get(slots).status_code == 401
    fresh, _ = _login("staff@tenantc.com")
    events = fresh.get(API + "?month=5&year=2032").json()["events"]
    assert [e["assigned_user_id"] for e in events if e["time"] == "11:30"] == [second]
