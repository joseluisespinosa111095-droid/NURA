"""Financial corrections and per-request business time across two isolated stores."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from uuid import uuid4

from core.utils import get_crm_timezone
from models import AuditLogModel, CommercePayment, CommerceSale, TenantModuleModel
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_platform_modules_admin import (
    _login_client, _seed_superadmin_and_default_owner, b3_env, migrated_template_db,
)

CLOSE = '/api/commerce/cash-close'


def test_recount_is_append_only_and_requires_reason(d1_env):
    c, h = _login('ventas@tallernorte.mx')
    start = c.get(CLOSE).json()
    payload = dict(day=start['day'], expected=start['amounts'], counted=10000, revision=0)
    assert c.post(CLOSE, headers=h, json=dict(payload, correction_reason='conteo')).status_code == 409
    first = c.post(CLOSE, headers=h, json=payload).json()
    assert first['difference'] == 10000
    payload.update(revision=1, counted=0)
    assert c.post(CLOSE, headers=h, json=payload).status_code == 422
    payload['correction_reason'] = 'captura'
    assert c.post(CLOSE, headers=h, json=dict(payload, counted=10000)).status_code == 409
    corrected = c.post(CLOSE, headers=h, json=payload).json()
    assert corrected['difference'] == 0 and corrected['revision'] == 2
    assert corrected['correction_reason'] == 'captura' and corrected['amounts'] == start['amounts']
    assert c.post(CLOSE, headers=h, json=payload).status_code == 409
    assert c.post(CLOSE, headers=h, json=dict(payload, revision=2)).status_code == 409
    assert c.get(CLOSE+'/history').json() == [corrected, first]
    with d1_env['SessionLocal']() as db:
        log = db.query(AuditLogModel).filter_by(tenant_id=d1_env['t_a'],
                event_type='COMMERCE_CASH_CLOSED', resource_id=str(corrected['id'])).one()
        assert log.actor_user_id == d1_env['u_a']
        assert json.loads(log.details_json)['previous_close_id'] == str(first['id'])


def test_platform_zone_and_fallback(b3_env, monkeypatch):
    monkeypatch.setenv('CRM_TIMEZONE','America/Tijuana')
    ids = _seed_superadmin_and_default_owner(b3_env['SessionLocal'])
    admin, h, _ = _login_client('super@nura.nura.io',ids['password'])
    owner, oh, _ = _login_client('owner@default.nura.io',ids['password'])
    path = f"/api/platform/tenants/{ids['default_tenant_id']}/modules"
    def change(zone):
        return {'modules':[dict(module_code='CORE',is_enabled=True,config_json={'crm_timezone':zone})]}
    def zone():
        return owner.get('/api/auth/me').json()['crm_timezone']
    assert zone() == 'America/Tijuana'
    assert owner.patch(path,headers=oh,json=change('UTC')).status_code == 403
    assert admin.patch(path,headers=h,json=change('America/Cancun')).is_success
    assert zone() == 'America/Cancun'
    assert admin.patch(path,headers=h,json=change('America/Invalid')).status_code == 400
    assert zone() == 'America/Cancun'
    assert admin.patch(path,headers=h,json=change(None)).is_success
    assert zone() == 'America/Tijuana'
    data = dict(name='Zona Cancún',slug='zona-cancun',owner_email='local@ejemplo.mx',
                owner_password='GoodPass123!',crm_timezone='America/Cancun')
    result = admin.post('/api/platform/tenants',headers=h,json=data)
    assert result.is_success, result.text
    fresh, _, _ = _login_client(data['owner_email'],data['owner_password'])
    assert fresh.get('/api/auth/me').json()['crm_timezone'] == data['crm_timezone']


def test_midnight_and_concurrent_tenants(d1_env, monkeypatch):
    from services import sales, cash_close
    instant = datetime(2026,12,26,5,30,tzinfo=timezone.utc)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)
    monkeypatch.setenv('CRM_TIMEZONE','UTC')
    monkeypatch.setattr(sales,'datetime',Clock)
    monkeypatch.setattr(cash_close,'datetime',Clock)
    with d1_env['SessionLocal']() as db:
        for suffix,zone in [('a','America/Cancun'),('b','America/Los_Angeles')]:
            tid = d1_env['t_'+suffix]
            db.query(TenantModuleModel).filter_by(tenant_id=tid,module_code='CORE').one().config_json = {'crm_timezone':zone}
            sale = CommerceSale(tenant_id=tid,direct_key=str(uuid4()),number='VTA-000001',
                total=145000,deposit=145000,months=0,lines=[],created_at=instant)
            db.add(sale)
            db.flush()
            db.add(CommercePayment(tenant_id=tid,sale_id=sale.id,actor_id=d1_env['u_'+suffix],
                request_key=str(uuid4()),number='REC-000001',amount=145000,balance=0,method='cash',
                customer_name='Público general',created_at=instant))
        db.commit()
    a, h = _login('ventas@tallernorte.mx')
    b, _ = _login('ventas@clinicasur.mx')
    def read(client):
        data = client.get(CLOSE).json()
        return (data['day'], data['amounts']['cash'])
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(read,[a,b]*3)) == [('2026-12-26',145000),('2026-12-25',145000)]*3
    data = a.get(CLOSE).json()
    assert a.post(CLOSE,headers=h,json=dict(day=data['day'],expected=data['amounts'],
        counted=145000,revision=0)).json()['zone']=='America/Cancun'
    assert get_crm_timezone().key == 'UTC'


def test_zone_in_browser_and_correct_count():
    from tests.test_broker_frontend import _run_cdp_eval
    out = _run_cdp_eval("""(async()=>{
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],crm_timezone:'America/Cancun'};
        const instant=new Date('2026-12-26T05:30Z');
        const local=crmLocalInput(instant);
        currentUser.crm_timezone='America/Los_Angeles';
        const pacific=crmLocalInput(instant);
        const amounts={cash:0,card:0,transfer:0,other:0,total:0,pending:0,sales:0,receipts:0};
        const previous={day:'2026-12-25',at:instant.toISOString(),revision:1,actor:'Ana',counted:10000,difference:10000,amounts};
        let payload;
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST'){
                payload=JSON.parse(opts.body);
                return Response.json({...previous,...payload,revision:2,difference:0});
            }
            return Response.json(url.endsWith('/cash-close')?{day:previous.day,amounts,previous}:{items:[],today:previous.day});
        };
        const wait=async selector=>{
            for(let i=0;i<100 && !document.querySelector(selector);i++) await new Promise(r=>setTimeout(r,10));
            return document.querySelector(selector);
        };
        window.confirm=()=>true;
        NuraSales.list();
        (await wait('#sales-body [data-action=cash]')).click();
        (await wait('#sales-body summary')).click();
        const form=await wait('#cash-count');
        form.elements.amount.value='0';
        form.elements.reason.value='conteo';
        form.requestSubmit();
        await wait('#sales-body [data-action=closes]');
        return {local,pacific,counted:payload?.counted,reason:payload?.correction_reason};
    })()""",viewport_width=390)
    assert out == dict(local='2026-12-26T00:30',pacific='2026-12-25T21:30',counted=0,reason='conteo')


def test_calendar_receipt_and_dst(d1_env,monkeypatch):
    from models import InteractionModel
    from services import sales_pdf
    from tests.test_commerce_sales import accepted
    with d1_env['SessionLocal']() as db:
        db.query(TenantModuleModel).filter_by(tenant_id=d1_env['t_a'],module_code='CORE').one().config_json = {'crm_timezone':'America/Cancun'}
        db.query(TenantModuleModel).filter_by(tenant_id=d1_env['t_b'],module_code='CORE').one().config_json = {'crm_timezone':'America/Los_Angeles'}
        db.commit()
    a,h,q,p = accepted(d1_env)
    payload=dict(customer_id=p['customer_id'],activity_type='MEETING',scheduled_at='2030-01-01T00:30')
    assert a.post('/api/leads/calendar',headers=h,json=payload).status_code==201
    events=a.get('/api/leads/calendar?month=1&year=2030').json()['events']
    assert any(e['date']=='2030-01-01' and e['time']=='00:30' for e in events)
    sale=a.post(q+'/sale',headers=h,json=p).json()
    pid=sale['payments'][0]['id']
    with d1_env['SessionLocal']() as db:
        event=db.query(InteractionModel).filter_by(customer_id=p['customer_id'],interaction_type='MEETING').first()
        assert event.next_follow_up_at.replace(tzinfo=timezone.utc)==datetime(2030,1,1,5,30,tzinfo=timezone.utc)
        db.get(CommercePayment,pid).created_at=datetime(2026,12,26,5,30,tzinfo=timezone.utc)
        db.commit()
    rendered=[]
    para=sales_pdf.para
    def capture(value,*args,**kwargs):
        rendered.append(str(value))
        return para(value,*args,**kwargs)
    monkeypatch.setattr(sales_pdf,'para',capture)
    assert a.get(f'/api/commerce/payments/{pid}/pdf').status_code==200
    assert any('26/12/2026  00:30' in row for row in rendered)
    b,bh=_login('ventas@clinicasur.mx')
    for wall in ('2030-03-10T02:30','2030-11-03T01:30'):
        result=b.post('/api/leads/calendar',headers=bh,json=dict(payload,scheduled_at=wall))
        assert result.status_code==422 and 'ambiguo' in result.json()['detail']
