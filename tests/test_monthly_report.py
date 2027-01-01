from datetime import datetime, timedelta, timezone

import pytest

from models import CommerceSale, UserModel
from services.monthly_report import cutoff_for, report
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_commerce_sales import direct_data
from tests.test_commercial_review import NOW, ZONE, seed

URL = "/api/commerce/monthly-report"


def test_snapshot_splits_receipts_and_compares_matching_days(d1_env):
    with d1_env["SessionLocal"]() as db:
        seed(db, d1_env)
        data = report(db, d1_env["t_a"], NOW, current=True)
        s, p = data["selected"], data["previous"]
        assert (s["sold"], s["sales"], s["ticket"]) == (15001, 2, 7501)
        assert (s["collected"], s["earlier_sales"], s["payments"]) == (21001, 15000, 3)
        assert data["methods"] == {"cash":21001}
        assert (s["quotes"], s["converted"], s["conversion_bp"]) == (3, 1, 3333)
        assert data["products"] == [dict(name="Private service", amount=15001, quantity100=300)]
        assert (p["sold"], p["collected"], p["month"]) == (30000, 10000, "2026-02")
        assert data["balances"]["balance"] == data["balances"]["overdue"] == 14000
        assert data["balances"]["new_balance"] == 9000
        feb = report(db, d1_env["t_a"], cutoff_for("2026-02", NOW), current=False)
        assert feb["selected"]["sold"] == 39000
        assert feb["selected"]["collected"] == 19000
        assert feb["balances"]["balance"] == 20000
        assert feb["balances"]["overdue"] == 0
        assert not feb["selected"]["quotes"] and feb["selected"]["conversion_bp"] is None
        assert feb["previous"]["month"] == "2026-01"
        sale = db.query(CommerceSale).filter_by(tenant_id=d1_env["t_a"], number="VTA-2").one()
        sale.lines = None
        db.commit()
        partial = report(db, d1_env["t_a"], NOW, current=True)
        assert partial["selected"]["sold"] == 15001 and partial["excluded_sales"] == 1
        assert partial["products"][0]["amount"] == 5001


def test_closed_month_cutoff_dst_and_year():
    now = datetime(2026, 12, 2, tzinfo=ZONE)
    for month, following in [("2024-02","2024-03-01"),("2025-12","2026-01-01"),("2026-03","2026-04-01")]:
        cutoff = cutoff_for(month, now)
        assert cutoff + timedelta(microseconds=1) == datetime.fromisoformat(following).replace(tzinfo=ZONE)
    assert cutoff_for("2026-03", now).astimezone(timezone.utc).hour == 6


def test_real_direct_sale_discount_permissions_and_tenant_scope(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    assert c.post("/api/commerce/sales", headers=h, json=direct_data()).is_success
    r = c.get(URL)
    assert r.is_success and "no-store" in r.headers["cache-control"]
    data = r.json()
    assert data["selected"]["sold"] == data["selected"]["collected"] == 145000
    assert data["products"] == [dict(name="Limpieza dental", amount=145000, quantity100=150)]
    assert data["selected"]["conversion_bp"] is None and not data["balances"]["balance"]
    for invalid in ["2026-13", "2026-00", "2026-1", "9999-12", "0000-01", "2026-02-03"]:
        assert c.get(URL, params={"month":invalid}).status_code == 422
    other, _ = _login("ventas@clinicasur.mx")
    foreign = other.get(URL, params={"tenant_id":d1_env["t_a"]}).json()
    assert foreign["products"] == [] and foreign["selected"]["ticket"] is None
    core, _ = _login("owner@despachocore.mx")
    assert core.get(URL).status_code == 403
    with d1_env["SessionLocal"]() as db:
        db.get(UserModel,d1_env["u_a"]).role = "SALES_AGENT"
        db.commit()
    assert c.get(URL).status_code == 403


@pytest.mark.parametrize("width", [390,1280])
def test_month_selector_ranking_and_session_change(width):
    from tests.test_broker_frontend import _run_cdp_eval
    checks = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click(),checks={},calls=[];
        const wait=async fn=>{
            for(let n=0;n<140;n++){
                if(fn())return;
                await new Promise(resolve=>setTimeout(resolve,20));
            }
            throw Error(String(fn));
        };
        await new Promise(resolve=>setTimeout(resolve,150));
        currentUser={id:17,tenant_id:2,role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Tijuana'};
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');get('#app-view').classList.remove('hidden');
        const sums={sold:154000,sales:2,ticket:77000,quotes:4,converted:1,conversion_bp:2500,collected:44000,
            payments:2,earlier_sales:10000,month:'2026-03',through:'2026-03-12T17:30:00Z'};
        const data={selected:sums,previous:{...sums,month:'2026-02',through:'2026-02-12T18:30:00Z',sold:77000},
            methods:{cash:44000},balances:{balance:120000,new_balance:120000,overdue:0,overdue_customers:0},
            current:true,latest_month:'2026-03',timezone:'America/Tijuana',products:[
                {name:'<em>Prueba</em>',amount:140000,quantity100:100},
                {name:'Servicio',amount:14000,quantity100:350}]};
        let release;
        window.fetch=async url=>{
            if(url.startsWith('/api/commerce/monthly-report')){
                calls.push(url);
                if(calls.length===3)await new Promise(r=>release=r);
                return Response.json(calls.length===2?{...data,current:false,selected:data.previous,products:[]}:data);
            }
            if(url.startsWith('/api/commerce/results?'))return Response.json({quotes:0,to_sale:{percent:null},to_appointment:{percent:null}});
            return Response.json({items:[],total:0});
        };
        applyShellMode(false,currentUser);switchTab('results');
        await wait(()=>get('.act-rates'));
        checks.default=!get('#act-modes').hidden&&!calls.length;
        click('#act-monthly');await wait(()=>get('.mr-product'));
        checks.totals=get('.mr-summary').textContent.includes('1,540.00')&&get('.mr-summary').textContent.includes('25%');
        checks.mobile=get('.mr').scrollWidth<=get('.mr').clientWidth+1&&get('#mr-prev').offsetHeight>=44;
        checks.safe=!get('.mr em')&&get('.mr-product span').textContent==='<em>Prueba</em>';
        get('#mr-sort').value='quantity100';get('#mr-sort').dispatchEvent(new Event('change'));
        checks.sorted=get('.mr-product span').textContent==='Servicio';
        click('#mr-prev');await wait(()=>get('#mr-month')?.value==='2026-02');
        checks.month=calls[1].endsWith('?month=2026-02')&&!get('.mr-product')&&!get('#mr-next').disabled;
        click('#mr-current');await wait(()=>release);
        Activation.reset();currentUser={...currentUser,role:'SALES_AGENT',id:44};
        Activation.labels(currentUser);release();
        await new Promise(r=>setTimeout(r,60));
        checks.reset=get('#act-modes').hidden&&!get('.mr')&&!get('#act-report').textContent;
        return checks;
    })()""",viewport_width=width)
    assert len(checks)==7 and all(checks.values()),checks
