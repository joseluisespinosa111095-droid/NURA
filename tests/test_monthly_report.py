from datetime import datetime, timedelta, timezone

from io import BytesIO

import pytest
from openpyxl import load_workbook

from models import CommerceSale, UserModel
from services.monthly_report import annual_cutoff, cutoff_for, report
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
        assert data["annual"]["month"] == "2025-03"
        assert data["changes"]["annual"]["sold"] is None
        assert data["changes"]["previous"]["sold"] == -5000
        history = data["history"]
        assert len(history) == 12 and history[0]["month"] == "2025-04"
        assert history[0]["sold"] == 0 and history[0]["conversion_bp"] is None
        assert (history[-2]["sold"], history[-2]["collected"]) == (39000, 19000)
        assert (history[-1]["sold"], history[-1]["conversion_bp"]) == (15001, 3333)
        people = data["sellers"]
        assert [(r["name"], r["sold"]) for r in people] == [("Carlos Ventas", 10000), (None, 5001)]
        assert sum(r["collected"] for r in people) == 21001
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
    assert annual_cutoff(cutoff_for("2025-02", now), False).day == 29
    leap = datetime(2024, 2, 29, 12, tzinfo=ZONE)
    assert annual_cutoff(leap, True) == cutoff_for("2023-02", now)
    assert annual_cutoff(NOW, True) == NOW.replace(year=2025)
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
    assert c.get(URL+"?export=pdf").status_code == 403
    agent = c.get("/api/commerce/summary?include_progress=true")
    assert agent.is_success and "monthly_progress" not in agent.json()
    assert c.post(URL+"/goals", headers=h, json=dict(month=data["selected"]["month"], revision=0,
                  sold=10, collected=None)).status_code == 403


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
        data.annual={...sums,month:'2025-03',through:'2025-03-12T17:30:00Z'};
        data.changes={previous:{sold:10000},annual:{sold:0}};
        data.goals={revision:0,sold:100000,sold_bp:15400,collected:null};
        data.sellers=[{name:'<em>Equipo</em>',sales:2,quotes:4,sold:154000,ticket:77000,collected:44000}];
        data.history=Array.from({length:12},(_,i)=>({...sums,month:new Date(Date.UTC(2025,3+i,1)).toISOString().slice(0,7)}));
        let release,post;

        window.fetch=async (url,options)=>{
            if(url.endsWith('/monthly-report/goals')){
                post=JSON.parse(options.body);
                return Response.json({}, {status:409});
            }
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
        checks.files=get('.mr-download a').href.endsWith('month=2026-03&export=xlsx')&&!!get('a[download$=".pdf"]');
        checks.team=get('#mr-sellers').textContent.includes('<em>Equipo</em>')&&get('.mr-target').textContent.includes('154%');
        click('#mr-bars button');
        get('#mr-view').value='conversion_bp';get('#mr-view').dispatchEvent(new Event('change'));
        checks.chart=document.querySelectorAll('#mr-bars button').length===12&&get('#mr-detail').textContent.includes('abril')
            &&get('#mr-detail').textContent.includes('25%');
        get('#mr-goals').elements.sold.value='1234,56';
        get('#mr-goals').requestSubmit();
        await wait(()=>get('#mr-goals [role=status]').textContent.includes('cambió'));
        checks.save=post.sold===123456&&post.collected===null&&post.month==='2026-03';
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
    assert len(checks)==11 and all(checks.values()),checks


def test_targets_exports_and_stale_edits(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    assert c.post("/api/commerce/sales", headers=h, json=direct_data()).is_success
    month = c.get(URL).json()["selected"]["month"]
    path = URL + "/goals"
    goal = dict(month=month, sold=100000, collected=290000, revision=0)
    assert c.post(path, json=goal).status_code == 403
    for invalid in (dict(sold=0), dict(collected=True), dict(month="9999-01"), dict(tenant_id=2)):
        assert c.post(path, headers=h, json={**goal, **invalid}).status_code == 422
    assert c.post(path, headers=h, json=goal).json()["revision"] == 1
    assert c.post(path, headers=h, json=goal).status_code == 409
    assert c.get(URL).json()["goals"] == dict(sold=100000, sold_bp=14500,
                                              collected=290000, collected_bp=5000, revision=1)
    other, _ = _login("ventas@clinicasur.mx")
    assert other.get(URL).json()["goals"]["sold"] is None
    assert not other.get(URL).json()["sellers"]
    summary = c.get("/api/commerce/summary")
    assert "no-store" in summary.headers["cache-control"]
    progress = summary.json()["monthly_progress"]
    assert progress["goals"] == c.get(URL).json()["goals"]
    assert len(progress["history"]) == 12
    assert progress["history"][-1] == dict(month=month, sold=145000, collected=145000)
    empty = other.get("/api/commerce/summary", params={"tenant_id": d1_env["t_a"]}).json()["monthly_progress"]
    assert empty["goals"]["sold"] is None and all(not r["sold"] and not r["collected"] for r in empty["history"])
    foreign = other.get(URL+"?export=xlsx").content
    assert load_workbook(BytesIO(foreign))["Resultados"]["B6"].value == 0
    with d1_env["SessionLocal"]() as db:
        sale = db.query(CommerceSale).filter_by(tenant_id=d1_env["t_a"]).one()
        sale.lines = [dict(sale.lines[0], description="=1+2")]
        db.commit()
    excel = c.get(URL+"?export=xlsx")
    assert "no-store" in excel.headers["cache-control"] and "attachment" in excel.headers["content-disposition"]
    book = load_workbook(BytesIO(excel.content))
    assert len(book.sheetnames) == 6 and book["Resultados"]["B6"].value == 1450
    assert book["Metas"]["C6"].value == 1.45 and book["Evolución"]["C17"].value == 1450
    assert book["Productos y servicios"]["A6"].data_type == "s"
    pdf = c.get(URL+"?export=pdf")
    assert pdf.content.startswith(b"%PDF") and "no-store" in pdf.headers["cache-control"]
    assert c.get(URL+"?export=csv").status_code == 422
    clear = dict(goal, revision=1, sold=None, collected=None)
    assert c.post(path, headers=h, json=clear).json()["revision"] == 2
    assert c.get(URL).json()["goals"]["sold_bp"] is None
    assert c.post(path, headers=h, json=clear).status_code == 409
