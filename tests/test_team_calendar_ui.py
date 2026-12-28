"""Exercise the actual shared picker in the mobile browser fixture."""
from tests.test_broker_frontend import _run_cdp_eval


def test_provider_columns_and_duration_picker():
    out = _run_cdp_eval("""(async()=>{
        const by = s=>document.querySelector(s);
        const wait=async fn=>{
            for(let i=0;i<140;i++){if(fn())return;await new Promise(r=>setTimeout(r,20));}
            throw Error('Timeout '+fn);
        };
        currentUser={id:1,role:'OWNER_ADMIN',enabled_modules:['CORE'],crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        const config={revision:1,providers:[{id:1,name:'Equipo A'},{id:2,name:'Equipo B'}],
            week:Array(7).fill({open:true,start:540,end:1080,pause_start:780,pause_end:840}),
            timezone:currentUser.crm_timezone};
        const blocks=[{start:615,end:645,provider:1},{start:630,end:660,provider:2}];
        const posts=[];
        window.fetch=async(url,opts={})=>{
            if(url.startsWith('/api/leads/calendar/slots?'))return Response.json({...config,blocks});
            if(url.startsWith('/api/leads/calendar?'))return Response.json({booking:config,events:[]});
            if(url==='/api/leads/calendar' && opts.method==='POST')posts.push(JSON.parse(opts.body));
            if(url.startsWith('/api/directory?'))return Response.json({total:1,items:[
                {kind:'customer',id:17,name:'Ejemplo',code:'C-17',phone:'5551234567'}]});
            return Response.json({items:[],total:0});
        };
        await loadCrmCalendar('main-calendar-root');
        const columns=document.querySelectorAll('#main-calendar-root .ag-col:not(.ag-axis)').length;
        await openCalendarScheduleModal('2032-05-10');
        by('#csf-results button').click();
        await wait(()=>by('.ag-picker [data-time="600"]')&&!by('.ag-picker[aria-busy]'));
        const pick=s=>by('.ag-picker '+s);
        pick('[data-person="1"]').click();
        pick('[data-time="600"]').click();
        const blocked=by('#csf-submit-btn').disabled && pick('.ag-note').textContent.includes('10:15');
        await handleCalendarScheduleSubmit();
        if(posts.length)throw Error('Clash submitted');
        // Changing the theme mid-booking must preserve the selection and conflict.
        by('#profile-appearance .nura-theme-switch').click();
        const slotStyle = t=>getComputedStyle(pick('.ag-slots [data-time="'+t+'"]'));
        const night=by('#csf-submit-btn').disabled &&
            pick('[data-person="1"]').getAttribute('aria-pressed')==='true' &&
            slotStyle(600).backgroundColor !== slotStyle(615).backgroundColor &&
            slotStyle(615).textDecorationLine.includes('line-through');
        pick('[data-person="2"]').click();
        const fits=!by('#csf-submit-btn').disabled && pick('.ag-note').textContent.includes('10:30');
        const short=pick('.ag-slots [data-time="615"]').textContent.includes('Solo 15 min');
        const duration=pick('[data-duration]');
        duration.value='45'; duration.dispatchEvent(new Event('change',{bubbles:true}));
        const changed=by('#csf-submit-btn').disabled;
        const again=pick('[data-duration]');
        again.value='30';again.dispatchEvent(new Event('change',{bubbles:true}));
        await handleCalendarScheduleSubmit();
        return {columns,blocked,night,fits,short,changed,posts};
    })()""",viewport_width=390)
    assert out["columns"] == 2
    assert all(out[k] for k in ("blocked","night","fits","short","changed")),out
    assert len(out["posts"]) == 1
    request = out["posts"][0]
    assert request["customer_id"] == 17 and request["assigned_user_id"] == 2
    assert request["scheduled_at"] == "2032-05-10T10:00" and request["duration_minutes"] == 30


def test_team_member_needs_a_role_and_explicit_calendar_selection():
    out = _run_cdp_eval("""(async()=>{
        const by = selector => document.querySelector(selector);
        const wait = async fn => {
            for(let i=0;i<100;i++){if(fn())return;await new Promise(r=>setTimeout(r,20));}
            throw Error('Waiting for '+fn);
        };
        currentUser={id:1,role:'OWNER_ADMIN',enabled_modules:['CORE'],crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        const users=[{id:1,name:'Alpha'},{id:2,name:'Beta'},{id:3,name:'Reception'}];
        const calls=[];
        window.fetch=async(url,opts={})=>{
            if(url==='/api/admin/users')return Response.json([]);
            if(url==='/api/leads/calendar/settings'){
                if(opts.method==='POST'){
                    calls.push(JSON.parse(opts.body));
                    return Response.json({revision:1});
                }
                return Response.json({revision:0,week:[],users,providers:[],timezone:'America/Tijuana'});
            }
            return Response.json({events:[]});
        };
        await openTeamModal();
        const role=by('#new-member-role');
        const explicit=role.required && role.value==='' && !role.checkValidity();
        by('#team-booking-settings').click();
        await wait(()=>by('.ag-settings [name=provider]'));
        const checked=()=>Array.from(document.querySelectorAll('.ag-settings [name=provider]:checked'),n=>+n.value);
        const before=checked();
        by('.ag-settings [name=provider][value="2"]').click();
        by('.ag-settings [data-index="0"] [data-pause]').click();
        by('.ag-settings [type=submit]').click();
        await wait(()=>calls.length===1 && !by('.ag-settings[open]'));
        return {explicit,before,ids:calls[0].provider_ids,revision:calls[0].revision,
            count:calls[0].week.length,break:calls[0].week[0].pause_start,
            sunday:calls[0].week[6].open};
    })()""", viewport_width=390)
    assert out["explicit"] and out["before"]==[1] and out["ids"]==[1,2]
    assert out["revision"]==0 and out["count"]==7 and not out["sunday"]
    assert 540 < out["break"] < 1080
