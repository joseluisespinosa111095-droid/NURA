"""Shared inbox. Test contacts, workers and messages only."""
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from models import AuditLogModel, InboxMessage, UserModel
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db

ROOT = "/api/inbox"
LIST = ROOT + "/threads"
SUMMARY = ROOT + "/summary"


@pytest.fixture
def workers(d1_env):
    with d1_env["SessionLocal"]() as db:
        password = db.get(UserModel, d1_env["u_a"]).password_hash
        users = [UserModel(tenant_id=d1_env["t_a"], full_name=f"Equipo <{i}>", email=f"team{i}@tallernorte.mx",
                           password_hash=password, role=role, is_active=i != 2, is_superadmin=i == 3)
                 for i, role in enumerate(("SALES_AGENT", "OPERATIONS_OFFICER", "SALES_AGENT", "OWNER_ADMIN"))]
        db.add_all(users)
        db.commit()
        return [u.id for u in users]


def log(client, headers, env, direction="incoming", channel="email"):
    result = client.post(ROOT + "/messages", headers=headers, json=dict(
        kind="customer", contact_id=env["cust_a_id"], channel=channel, direction=direction,
        request_key=str(uuid4()), body="Mensaje de prueba"))
    assert result.is_success, result.text
    return LIST + "/" + str(result.json()["id"])


def test_assign_transfer_permissions_and_audit(d1_env, workers):
    c, h = _login("ventas@tallernorte.mx")
    a, ah = _login("team0@tallernorte.mx")
    b, bh = _login("team1@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    team = a.get(ROOT + "/team")
    assert team.headers["cache-control"] == "no-store" and "@" not in team.text
    assert {m["id"] for m in team.json()["items"]} == {d1_env["u_a"], *workers[:2]}
    view = log(c, h, d1_env)
    path = view + "/assignment"

    def change(client, headers, target, version):
        return client.patch(path, headers=headers, json=dict(assigned_user_id=target, revision=version))

    assert change(c, {}, workers[0], 0).status_code == 403
    assert change(other, oh, d1_env["u_b"], 0).status_code == 404
    for invalid in (d1_env["u_b"], workers[2], workers[3]):
        assert change(c, h, invalid, 0).status_code == 404
    assert change(a, ah, workers[1], 0).status_code == 403
    assert change(a, ah, workers[0], 0).json()["revision"] == 1
    assert change(b, bh, workers[1], 0).status_code == 409
    assert change(b, bh, workers[1], 1).status_code == 403
    assert not b.get(LIST + "?assignee=mine").json()["items"]
    assert not b.get(LIST + "?assignee=unassigned").json()["items"]
    assert a.get(LIST + "?assignee=mine&unread_only=true&channel=email").json()["items"][0]["revision"] == 1
    assert b.get(LIST + f"?assignee={workers[0]}").json()["items"][0]["assigned_name"] == "Equipo <0>"
    assert change(a, ah, workers[1], 1).json()["revision"] == 2
    assert b.get(view).json()["assigned_user_id"] == workers[1]
    assert change(c, h, None, 2).json()["revision"] == 3
    assert change(c, h, workers[0], 0).status_code == 409
    assert change(c, h, workers[0], 3).json()["revision"] == 4
    with d1_env["SessionLocal"]() as db:
        events = db.query(AuditLogModel).filter_by(event_type="INBOX_ASSIGN").order_by(AuditLogModel.id).all()
        assert len(events) == 4
        details = json.loads(events[1].details_json)
        assert details["previous_assigned_user_id"] == str(workers[0])
        assert details["assigned_user_id"] == str(workers[1])
        assert "Equipo" not in str(details) and "Mensaje" not in str(details)
        db.get(UserModel, workers[0]).is_active = False
        db.commit()
    assert b.get(LIST + "?assignee=unassigned").json()["items"][0]["assigned_user_id"] is None
    assert change(b, bh, workers[1], 4).is_success


def test_own_reads_are_monotonic_and_tenant_scoped(d1_env, workers):
    c, h = _login("ventas@tallernorte.mx")
    a, _ = _login("team0@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    view = log(c, h, d1_env)
    first = c.get(view).json()["messages"][-1]["id"]
    log(c, h, d1_env, "note")
    log(c, h, d1_env, "outgoing")
    assert c.get(SUMMARY).json()["unread"] == 1
    log(c, h, d1_env)
    second = c.get(view).json()["messages"][-1]["id"]
    different = log(c, h, d1_env, "note", "instagram")
    bad = c.get(different).json()["messages"][-1]["id"]
    path = view + "/read"
    assert c.post(path, json=dict(last_id=first)).status_code == 403
    assert other.post(path, headers=oh, json=dict(last_id=first)).status_code == 404
    assert other.get(SUMMARY).json()["unread"] == 0
    assert c.post(path, headers=h, json=dict(last_id=bad)).status_code == 404
    assert c.post(path, headers=h, json=dict(last_id=first, user_id=workers[0])).status_code == 422
    assert c.post(path, headers=h, json=dict(last_id=first)).is_success
    summary = c.get(SUMMARY)
    assert summary.headers["cache-control"] == "no-store"
    assert summary.json() == dict(user_id=d1_env["u_a"], tenant_id=d1_env["t_a"], unread=1, latest=second)
    focused = c.get(SUMMARY, params={"thread_id": view.split("/")[-1]})
    assert focused.json()["thread_latest"] == second
    assert c.get(SUMMARY, params={"thread_id": different.split("/")[-1]}).json()["thread_latest"] is None
    assert c.get(LIST + "?unread_only=true").json()["items"][0]["unread"] == 1
    for mid in (second, first, second):
        assert c.post(path, headers=h, json=dict(last_id=mid)).is_success
    assert not c.get(LIST + "?unread_only=true").json()["items"]
    assert c.get(SUMMARY).json()["unread"] == 0
    assert a.get(view).json()["unread"] == a.get(SUMMARY).json()["unread"] == 2
    assert c.get(view).json()["state"] == "pending"


def test_response_uses_first_unanswered_message_across_pages(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    view = log(c, h, d1_env)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with d1_env["SessionLocal"]() as db:
        first = db.query(InboxMessage).one()
        first.created = start
        sequence = ["incoming", "note", "outgoing", "outgoing", "incoming"] + ["note"]*51 + ["incoming"]
        for minutes, direction in enumerate(sequence, 1):
            db.add(InboxMessage(tenant_id=first.tenant_id, thread_id=first.thread_id, author_id=first.author_id,
                                direction=direction, created=start+timedelta(minutes=minutes),
                                request_key=str(uuid4()), body="Prueba"))
        db.commit()
    detail = c.get(view).json()
    assert detail["more"] and len(detail["messages"]) == 50
    for row in (detail, c.get(LIST).json()["items"][0]):
        assert row["unread"] == 4 and row["response_seconds"] == 180
        assert datetime.fromisoformat(row["waiting_since"]) == start + timedelta(minutes=5)


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_shared_inbox(width):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s),click=s=>get(s).click();
        const wait=async fn=>{
            for(let i=0;i<150;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,15));
            }
            throw Error('Timeout '+fn);
        };
        const change=(s,value)=>{
            get(s).value=value;
            get(s).dispatchEvent(new Event('change'));
        };
        const viewer={id:3,tenant_id:8,role:'SALES_AGENT',enabled_modules:['CORE'],full_name:'Alex'};
        currentUser=viewer;
        NuraI18n.currentLang='es';
        document.cookie='csrf_token=teamtest; path=/';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        if(WIDTH===390)document.documentElement.dataset.nuraTheme='dark';
        const checks={},writes=[],queries=[];
        const person={kind:'customer',id:42,name:'Ana',state:'ACTIVE',phone:'5550001111'};
        const created=new Date(Date.now()-240000).toISOString();
        let mid=21,unread=1,assigned=null,revision=0;
        const item=()=>({id:51,channel:'email',name:person.name,preview:'Hola',updated:created,
            state:'pending',unread,waiting_since:created,revision,assigned_user_id:assigned,
            assigned_name:assigned===4?'Sol <em>Test</em>':'Alex'});
        window.fetch=async(url,opts={})=>{
            if(opts.body){
                const body=JSON.parse(opts.body);
                writes.push({url,body});
                if(url.endsWith('/read'))unread=0;
                if(url.endsWith('/assignment')){assigned=body.assigned_user_id;revision++;}
                return Response.json({id:51});
            }
            if(url.includes('/summary'))return Response.json({user_id:3,tenant_id:8,unread,
                latest:unread?mid:null,thread_latest:unread?mid:null});
            if(url.endsWith('/team'))return Response.json({user_id:3,items:[
                {id:3,name:'Alex'},{id:4,name:'Sol <em>Test</em>'}]});
            if(url.endsWith('/templates'))return Response.json({items:[],business:'Demo'});
            if(url.endsWith('/threads/51'))return Response.json({...item(),person,
                messages:[{id:mid,body:'Hola',direction:'incoming',created,author:'Demo'}]});
            if(url.includes('/threads?'))queries.push(url);
            return Response.json({items:[item()]});
        };
        applyShellMode(false,viewer);
        switchTab('inbox');
        await wait(()=>get('.ib-unseen') && get('#ib-count').textContent==='1' && get('#ib-assignee').options.length===4);
        checks.initial=!writes.length && get('.ib-item').textContent.includes('Sin asignar') &&
            get('.ib-item').textContent.includes('En espera');
        click('#ib-filters');
        change('#ib-assignee','4');
        click('#ib-unread');
        await wait(()=>queries.at(-1).includes('unread_only=true'));
        checks.filters=queries.at(-1).includes('assignee=4');
        change('#ib-assignee','');
        click('#ib-unread');
        await wait(()=>!queries.at(-1).includes('unread_only'));
        click('.ib-item');
        await wait(()=>get('#ib-assign') && get('#ib-count').hidden && !get('.ib-unseen'));
        checks.read=writes.length===1 && writes[0].body.last_id===21 && writes[0].url.endsWith('/51/read');
        const draft=get('#ib-body');
        draft.value='Nota pendiente';
        draft.dispatchEvent(new Event('input'));
        mid++;unread=1;
        document.dispatchEvent(new Event('visibilitychange'));
        await wait(()=>get('#ib-reload').textContent==='Ver nuevos');
        checks.alert=get('#ib-count').textContent==='1' && !!get('.nura-toast') &&
            get('#ib-body')===draft && writes.length===1;
        click('#ib-reload');
        await wait(()=>writes.length===2 && get('#ib-count').hidden);
        checks.newest=writes[1].body.last_id===22 && get('#ib-body').value==='Nota pendiente';
        click('#ib-assign');
        click('#ib-apply');
        await wait(()=>get('#ib-assign')?.textContent.includes('Tú'));
        checks.claim=writes[2].body.revision===0 && writes[2].body.assigned_user_id===3;
        click('#ib-assign');
        await wait(()=>get('#ib-target')?.options.length===3 && !get('#ib-target').disabled);
        change('#ib-target','4');
        click('#ib-apply');
        await wait(()=>get('#ib-team strong')?.textContent.includes('Sol'));
        checks.transfer=writes[3].body.revision===1 && writes[3].body.assigned_user_id===4 &&
            !get('#ib-team em') && !get('#ib-assign') && get('#ib-body').value==='Nota pendiente';
        checks.fit=get('.ib-frame').scrollWidth<=get('.ib-frame').clientWidth+1 &&
            get('#ib-team').scrollWidth<=get('#ib-team').clientWidth+1 && get('.ib-log').clientHeight>0;
        const count=queries.length;
        document.cookie='csrf_token=another-session; path=/';
        click('#ib-unread');
        await wait(()=>!get('#tab-inbox').textContent);
        checks.session=queries.length===count && get('#ib-count').hidden;
        Inbox.configure(null);
        checks.logout=get('#ib-count').hidden && !get('#ib-count').textContent && !get('#tab-inbox').textContent;
        return checks;
    })()""".replace("WIDTH", str(width)), viewport_width=width)
    assert result and all(result.values()), result
