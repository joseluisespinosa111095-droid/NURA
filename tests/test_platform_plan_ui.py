"""Exercise the real plan editor with synthetic organizations and mocked network responses."""
import pytest

from tests.test_broker_frontend import _run_cdp_eval


@pytest.mark.parametrize("width", [390, 1280])
def test_plan_editor_and_session_change(width):
    checks = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), checks={};
        const wait=async fn=>{
            for(let i=0;i<100;i++){
                if(fn())return;
                await new Promise(done=>setTimeout(done,10));
            }
            throw Error(String(fn));
        };
        await new Promise(r=>setTimeout(r,150));
        currentUser={id:7,is_superadmin:true,tenant_slug:'platform',role:'OWNER_ADMIN',enabled_modules:[]};
        NuraI18n.currentLang='es';
        get('#app-view').classList.remove('hidden');
        get('#auth-view').classList.add('hidden');
        get('#platform-org-detail-modal').classList.remove('hidden');
        get('#plat-detail-body').classList.remove('hidden');
        const panel=get('#plat-detail-pane-plan'),tab=get('#plat-detail-tab-btn-plan');
        const data={tenant_id:23,settings:{plan:null,revision:0,status:'unassigned',seat_limit:null,
            whatsapp:null,intelligence:null,trial_start:null,trial_end:null},active_users:2,users_7d:1,
            adoption:60,storage:{documents:2048,catalog:0,properties:0,whatsapp:0},modules:['CORE','COMMERCE'],
            advice_used:2,advice_limit:20,timezone:'America/Tijuana',today:'2027-01-01'};
        let sent, release, late=false;
        window.fetch=async(url,opts)=>{
            if(url!=='/api/platform/tenants/23/subscription')throw Error(url);
            if(late)await new Promise(r=>release=r);
            if(opts.method==='PATCH'){
                sent=JSON.parse(opts.body);
                data.settings={...sent,revision:1};
                return Response.json(data.settings);
            }
            return Response.json(data);
        };
        platformSelectedTenant={id:23,slug:'demo',name:'Proyecto'};
        PlatformPlan.configure(platformSelectedTenant);
        tab.click();
        await wait(()=>panel.querySelector('form'));
        const form=panel.querySelector('form'),f=form.elements;
        checks.layout=!panel.hidden&&panel.clientWidth>0&&panel.scrollWidth<=panel.clientWidth+1;
        checks.usage=panel.textContent.includes('2 / 20')&&panel.textContent.includes('2 KiB');
        f.plan.value='pro';f.status.value='trial';f.status.dispatchEvent(new Event('input',{bubbles:true}));
        checks.range=!form.checkValidity();
        f.trial_start.value='2027-01-01';f.trial_end.value='2027-01-10';
        f.intelligence.value='on';f.seat_limit.value='1';
        checks.limit=!form.checkValidity();
        f.seat_limit.value='3';
        form.requestSubmit();
        await wait(()=>sent&&panel.querySelector('[role=status]')?.textContent.includes('guardados'));
        checks.save=sent.plan==='pro'&&sent.seat_limit===3&&sent.intelligence===true&&sent.whatsapp===null&&sent.revision===0;
        late=true;
        panel.querySelector('#plan-reload').click();
        await wait(()=>release);
        closePlatformOrgDetailModal();
        release();
        await new Promise(r=>setTimeout(r,40));
        checks.reset=!panel.textContent&&tab.hidden;
        PlatformPlan.configure({slug:'platform'});
        checks.platform=tab.hidden;
        return checks;
    })()""",viewport_width=width)
    assert len(checks)==7 and all(checks.values()), checks
