from datetime import datetime, timedelta, timezone

from models import CommerceQuoteModel, InteractionModel, LeadModel, UserModel
from tests.test_commerce_delivery1 import _login, d1_env, d1_template_db
from tests.test_broker_frontend import _run_cdp_eval

QUEUE = "/api/daily-queue"
FUTURE = QUEUE + "/plan/upcoming"
DONE = QUEUE + "/plan/completed"


def test_move_without_contact_and_undo(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=6)
    result = c.post("/api/leads", headers=h, json=dict(
        first_name="Sol", last_name="Luna", phone_primary="55 9000 1144"))
    assert result.is_success, result.text
    key = result.json()["id"]
    with d1_env["SessionLocal"]() as db:
        lead = db.get(LeadModel, key)
        stage = lead.stage
        lead.last_contact_at = lead.next_action_at = lead.next_follow_up_at = old
        lead.next_follow_up_type = "CALL"
        db.add(InteractionModel(tenant_id=lead.tenant_id, lead_id=key, content="Nota",
            interaction_type="CALL", next_follow_up_at=old, next_follow_up_type="CALL",
            created_by_user_id=d1_env["u_a"]))
        db.commit()
    url = f"{QUEUE}/lead/{key}/plan"
    new = (now + timedelta(days=14)).isoformat()
    move = dict(mode="postpone", expected_at=old.isoformat(), next_action_at=new)
    assert c.post(url, json=move).status_code == 403
    assert other.post(url, headers=oh, json=move).status_code == 404
    assert c.post(url, headers=h, json=dict(move, tenant_id=2)).status_code == 422
    assert c.post(url, headers=h, json=dict(move, next_action_at=old.isoformat())).status_code == 422
    result = c.post(url, headers=h, json=move)
    assert result.is_success, result.text
    assert c.post(url, headers=h, json=move).status_code == 409
    assert not c.get(QUEUE).json()["priorities"]
    assert not c.get(DONE).json()["items"]
    assert c.get(FUTURE).json()["items"][0]["next_action_at"] == new
    assert not other.get(FUTURE).json()["items"]
    with d1_env["SessionLocal"]() as db:
        lead = db.get(LeadModel, key)
        assert lead.stage == stage and lead.last_contact_at.replace(tzinfo=timezone.utc) == old
        mirror = db.query(InteractionModel).filter_by(lead_id=key, content="Nota").one()
        assert mirror.next_follow_up_at.replace(tzinfo=timezone.utc).isoformat() == new
    undo = dict(mode="undo", expected_at=new, undo_id=result.json()["undo_id"])
    assert c.post(url, headers=h, json=undo).is_success
    assert c.post(url, headers=h, json=undo).status_code == 409
    assert len(c.get(QUEUE).json()["priorities"]) == 1
    assert c.post(url, headers=h, json=dict(move, mode="contact", note="En dos semanas")).is_success
    assert c.get(DONE).json()["items"][0]["client_name"] == "Sol Luna"
    assert not other.get(DONE).json()["items"]
    with d1_env["SessionLocal"]() as db:
        user = db.get(UserModel, d1_env["u_a"])
        user.role = "OPERATIONS_OFFICER"
        db.commit()
    ops, hdr = _login("ventas@tallernorte.mx")
    assert ops.post(url, headers=hdr, json=move).status_code == 403


def test_customer_call_does_not_move_another_visit(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    now = datetime.now(timezone.utc)
    key = d1_env["cust_a_id"]
    url = f"{QUEUE}/customer/{key}/plan"
    with d1_env["SessionLocal"]() as db:
        for kind in ["CALL", "MEETING"]:
            db.add(InteractionModel(tenant_id=d1_env["t_a"], customer_id=key,
                interaction_type=kind, content=kind, next_follow_up_type=kind,
                next_follow_up_at=now, created_by_user_id=d1_env["u_a"]))
        db.commit()
        ids = {r.interaction_type:r.id for r in db.query(InteractionModel).filter_by(customer_id=key)}
    payload = dict(mode="contact", expected_at=now.isoformat(), note="Retomar el viernes",
                   next_action_at=(now+timedelta(days=7)).isoformat(), interaction_id=ids["CALL"])
    assert c.post(url, headers=h, json=dict(payload, interaction_id=ids["MEETING"])).status_code == 409
    res = c.post(url, headers=h, json=payload)
    assert res.is_success, res.text
    assert c.post(url, headers=h, json=payload).status_code == 409
    assert c.get(QUEUE).json()["due_today"][0]["interaction_id"] == ids["MEETING"]
    future = c.get(FUTURE).json()["items"]
    assert len(future) == 1 and future[0]["last_note"] == payload["note"]
    assert future[0]["interaction_id"] == res.json()["interaction_id"]
    assert len(c.get(DONE).json()["items"]) == 1
    attempt = dict(interaction_id=res.json()["interaction_id"], channel="call",
                   note="No contestó", no_answer=True,
                   next_action_at=(now+timedelta(days=8)).isoformat())
    assert c.post(f"{QUEUE}/customer/{key}/result", headers=h, json=attempt).is_success
    assert c.get(DONE).json()["items"][0]["outcome"] == "no_answer"
    with d1_env["SessionLocal"]() as db:
        assert db.get(InteractionModel, attempt["interaction_id"]).outcome == "NO_ANSWER"


def test_quote_not_idle_before_agreed_date(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    now = datetime.now(timezone.utc)
    quote = c.post("/api/commerce/quotes", headers=h, json=dict(customer_id=d1_env["cust_a_id"],
        next_action_at=(now+timedelta(days=14)).isoformat(),
        items=[dict(description="Servicio", quantity=1, unit_price=300)])).json()
    with d1_env["SessionLocal"]() as db:
        db.get(CommerceQuoteModel, quote["id"]).updated_at = now - timedelta(days=4)
        db.commit()
    assert not c.get(QUEUE).json()["priorities"]
    row = c.get(FUTURE).json()["items"][0]
    assert row["entity_type"] == "deal"
    url = f"{QUEUE}/deal/{quote['id']}/plan"
    data = dict(mode="postpone", expected_at=row["next_action_at"],
                next_action_at=(now+timedelta(days=7)).isoformat())
    core, ch = _login("owner@despachocore.mx")
    assert core.post(url, headers=ch, json=data).status_code == 403
    assert c.post(url, headers=h, json=data).is_success
    assert c.get(FUTURE).json()["items"][0]["next_action_at"] == data["next_action_at"]
    assert not c.get(DONE).json()["items"]


def test_quick_call_phone_and_desktop():
    for width in [390, 1280]:
        result = _run_cdp_eval("""(async()=>{
            const get=s=>document.querySelector(s);
            const wait = async condition => {
                for(let i=0;i<150;i++){
                    if (condition()) return;
                    await new Promise(resolve=>setTimeout(resolve,20));
                }
                throw Error(String(condition)+' '+get('#dq-error-box').textContent+' '+get('#dq-plan').textContent);
            };
            const me = new URL('/api/auth/me',location.origin).href;
            await wait(()=>performance.getEntriesByName(me).length);
            await new Promise(r=>requestAnimationFrame(r));
            const row={entity_type:'lead',entity_id:4,client_name:'Ana',phone:'5512345678',
                activity_type:'CALL',stage_or_status:'CONTACTED',last_note:'Revisar propuesta',
                next_action_at:'2026-12-20T10:00:00Z'};
            const user={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
            const queue={enabled_modules:user.enabled_modules,priorities:[{key:'lead:4',reason:'overdue'}],due_today:[row]};
            let post;
            window.fetch=async(url,opts={})=>{
                if(opts.method==='POST'){post=JSON.parse(opts.body);return Response.json({...post,undo_id:2});}
                if(url.includes('/plan/upcoming')) return Response.json({items:[row]});
                if(url.includes('/plan/completed')) return Response.json({items:[{...row,at:row.next_action_at,outcome:'contact'}]});
                return Response.json(url==='/api/daily-queue'?queue:{items:[],events:[]});
            };
            currentUser=user;
            NuraI18n.currentLang='es';
            get('#app-view').classList.remove('hidden');
            applyShellMode(false,user);
            switchTab('daily-queue');
            await wait(()=>get('#dq-ranked .dq-task'));
            get('#dq-filter-open').click();
            const dialog=get('#dq-filter-dialog');
            const rect=dialog.getBoundingClientRect();
            const positioned=innerWidth<=639 ? Math.abs(rect.bottom-innerHeight)<2 :
                Math.abs(rect.top+rect.bottom-innerHeight)<2;
            const opened=dialog.open && !!get('#tab-perfil #dq-rules');
            get('#dq-filters [data-filter=due]').click();
            const filter=opened && !dialog.open && get('#dq-count-label').textContent.includes('Citas');
            get('#dq-filter-open').click();
            get('#dq-filters [data-filter=all]').click();
            const card=get('#dq-ranked .dq-task');
            const compact=card.classList.contains('dq-compact') && !!card.querySelector('.dq-book')
                && !!card.querySelector('.dq-message') && !card.querySelector('.dq-footer > button')
                && card.querySelector('.dq-next').textContent.includes('Registrar seguimiento');
            const phone=!!card.querySelector('a[href^="tel:"]');
            const note=card.querySelector('.dq-preview').textContent===row.last_note;
            card.querySelector('.dq-more summary').click();
            card.querySelector('.dq-more button[onclick^=openDailyPlan]').click();
            const postponed=get('#dq-sheet [name=mode]').value==='postpone' && get('#dq-sheet .dq-note').hidden;
            get('#dq-sheet [data-days="7"]').click();
            get('#dq-sheet button[type=submit]').click();
            await wait(()=>post && !get('#dq-sheet').open);
            const week=post.mode==='postpone' && post.note===null && post.expected_at===row.next_action_at
                && post.next_action_at.startsWith(crmLocalInput(new Date(),7).slice(0,10));
            await loadDailyQueue();
            post=null;
            get('#dq-ranked .dq-next').click();
            get('#dq-sheet [data-days="14"]').click();
            const fits=['#dq-sheet','#dq-ranked','#dq-views'].every(s=>get(s).scrollWidth<=get(s).clientWidth+1);
            const expected=crmLocalInput(new Date(),14).slice(0,10);
            get('#dq-sheet button[type=submit]').click();
            await wait(()=>post && !get('#dq-sheet').open);
            const moved=post?.mode==='contact' && post.next_action_at.startsWith(expected) && !get('#dq-sheet').open;
            get('#dq-views [data-view=upcoming]').click();
            await wait(()=>get('#dq-plan article button'));
            get('#dq-plan article button').click();
            const onlyDate=get('#dq-sheet [name=mode]').value==='postpone' && get('#dq-sheet .dq-note').hidden;
            get('#dq-sheet').close();
            get('#dq-views [data-view=completed]').click();
            await wait(()=>get('#dq-plan article'));
            const done=get('#dq-plan').textContent.includes('Ana');
            get('#dq-views [data-view=today]').click();
            await loadDailyQueue();
            post=null;
            get('#dq-ranked .dq-next').click();
            const retry=get('#dq-sheet [name=mode]');
            retry.value='missed';
            retry.dispatchEvent(new Event('change'));
            get('#dq-sheet button[type=submit]').click();
            await wait(()=>post && !get('#dq-sheet').open);
            const missed=post.no_answer===true && post.channel==='call' && !post.stage
                && post.next_action_at.startsWith(crmLocalInput(new Date(),1).slice(0,10));
            await loadDailyQueue();
            get('#dq-ranked .dq-next').click();
            const mode=get('#dq-sheet [name=mode]');
            mode.value='other';
            mode.dispatchEvent(new Event('change'));
            get('#dq-sheet [name=memo]').value='Nota de prueba';
            get('#dq-sheet button[type=submit]').click();
            const transferred=get('#dq-res-note').value==='Nota de prueba';
            get('#dq-options .dq-outcomes button:nth-child(2)').click();
            const simple=!get('#dq-res-note').required && get('#dq-res-stage').value==='CONTACT_ATTEMPTED';
            resetDailyQueue();
            return {filter,positioned,compact,postponed,week,missed,transferred,fits,phone,note,moved,onlyDate,done,simple,
                reset:!get('#dq-plan').textContent && get('#dq-notice').hidden};
        })()""", viewport_width=width)
        assert result and all(result.values()), result
