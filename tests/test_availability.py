import pytest

from tests.test_catalog_files import ITEMS, URL
from tests.test_commerce_delivery1 import d1_env, d1_template_db, _login
from tests.test_broker_frontend import _run_cdp_eval


def test_stock_conflict_blocks_batch_and_preserves_branch_and_tenant(d1_env):
    c, h = _login("ventas@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")

    def upload(qty, stamp, *, token=None, extra=""):
        raw = "SKU,Nombre,Precio,Stock:Centro,Fecha UTC\n" + f"001,Kit,50,{qty},{stamp}\n" + extra
        return c.post(URL + ("apply" if token else "preview"), headers=h,
                      files={"file": ("test.csv", raw.encode())}, data={"token": token} if token else {})

    at = "2025-06-02T10:00:00Z"
    first = upload(4, at).json()
    assert first["report"][0]["stock_changes"][0]["before"] is None
    assert upload(4, at, token=first["token"]).is_success
    assert upload("4.00", "2025-06-02T03:00:00-07:00").json()["unchanged"] == 1
    extra = "002,Otro,70,5," + at
    rejected = upload(0, "2025-06-02T03:00:00-07:00", extra=extra).json()
    assert rejected["errors"] == 1 and rejected["token"] is None
    assert "Centro" in rejected["report"][0]["error"]
    assert upload(0, at, extra=extra, token=first["token"]).status_code == 409
    assert c.get(ITEMS+"?search=002").json()["total"] == 0
    item = c.get(ITEMS+"?search=001").json()["items"][0]
    assert item["stock"]["Centro"]["qty"] == "4.00"
    later = "2025-06-03T10:00:00Z"
    change = upload(0, later).json()
    assert change["report"][0]["stock_changes"] == [
        dict(branch="Centro", before="4.00", after="0.00", at="2025-06-03T10:00:00+00:00")]
    assert upload(0, later, token=change["token"]).is_success
    foreign = other.post(ITEMS, headers=oh, json=dict(name="Privado", sku="001", item_type="product",
                                                      unit_price=1)).json()["id"]
    route = URL+"availability"
    res = c.get(route, params={"item_id": [item["id"], foreign, item["id"]]})
    assert "no-store" in res.headers["cache-control"]
    assert len(res.json()["items"]) == 1 and res.json()["items"][0]["stock"]["Centro"]["qty"] == "0.00"
    assert other.get(route, params={"item_id": item["id"]}).json()["items"] == []
    for ids in ([0], [2**31], [1]*101):
        assert c.get(route, params={"item_id": ids}).status_code == 422
    assert c.delete(ITEMS+"/"+str(item["id"]), headers=h).is_success
    assert not c.get(route, params={"item_id": item["id"]}).json()["items"]


@pytest.mark.parametrize("width", [390, 1280])
def test_branch_availability_in_quote_and_direct_sale(width):
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        const wait=async fn=>{
            for(let i=0;i<120;i++){if(fn())return;await new Promise(r=>setTimeout(r,20));}
            throw Error('Timeout: '+fn);
        };
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE']};
        NuraI18n.currentLang='es';applyShellMode(false,currentUser);NuraHome.configure(currentUser);
        const now=new Date().toISOString();
        const branch=(qty,at=now)=>({qty,at,source:'file'});
        const products=[
            {id:1,name:'Llanta <em>R16</em>',item_type:'product',unit_price:1200,sku:'010',
                stock:{Norte:branch('2.00'),Sur:branch('3.00'),Centro:branch('0.00'),
                       Otro:branch('9.00','2020-01-01T00:00:00Z')}},
            {id:2,name:'Kit',item_type:'product',unit_price:20,stock:{Sur:branch('3.00')}},
            {id:3,name:'Instalación',item_type:'service',unit_price:50}
        ];
        let reads=0, fail=false, delay=false, release;
        window.fetch=async url=>{
            if(url.startsWith('/api/commerce/items?'))return Response.json({items:products,total:3});
            if(url.startsWith('/api/commerce/catalog/availability?')){
                const ids=new URL(url,location.href).searchParams.getAll('item_id').map(Number);
                reads++;
                if(fail)return new Response('',{status:500});
                if(delay)await new Promise(resolve=>release=resolve);
                return Response.json({checked_at:now,items:products.filter(x=>ids.includes(x.id))
                    .map(x=>({...x,type:x.item_type}))});
            }
            return Response.json({items:[],total:0});
        };
        async function pick(id,index){
            click(id+' button');
            const sel=id+' .catalog-options button:nth-child('+index+')';
            await wait(()=>get(sel));click(sel);
        }
        function qty(sel,n){const input=get(sel);input.value=n;input.dispatchEvent(new Event('input',{bubbles:true}));}
        await openCommerceQuoteModal();
        const section=get('#cq-availability'), group=name=>section.querySelector('[data-branch="'+name+'"]');
        await pick('#cq-picker-row',1);await wait(()=>group('Norte'));
        const check={};
        check.safe=!section.querySelector('em') && group('Norte').dataset.state==='ok';
        qty('#cq-qty-1','3');
        check.partial=group('Norte').textContent.includes('Faltan 1') && group('Sur').dataset.state==='ok';
        await pick('#cq-picker-row',1);
        check.sum=!section.querySelector('[data-state=ok]') && group('Sur').textContent.includes('Faltan 1') &&
            group('Centro').textContent.includes('Faltan 4') && reads===1;
        check.old=group('Otro').dataset.state==='unknown';
        qty('#cq-qty-1','1');
        await pick('#cq-picker-row',2);await wait(()=>group('Norte')?.textContent.includes('Kit'));
        check.missing=group('Norte').dataset.state==='unknown' && group('Sur').dataset.state==='ok';
        group('Norte').open=true;
        check.width=section.scrollWidth<=section.clientWidth+1;
        fail=true;section.querySelector('button').click();await wait(()=>section.textContent.includes('No se pudieron'));
        check.failure=!section.querySelector('details');
        fail=false;section.querySelector('button').click();await wait(()=>group('Sur'));
        delay=true;section.querySelector('button').click();await wait(()=>release);
        closeCommerceQuoteModal();
        delay=false;release();await new Promise(r=>setTimeout(r,20));
        check.closed=section.hidden&&!section.textContent;
        click('#home-sale');click('[data-action=public]');
        await pick('#ds-catalog',3);await wait(()=>get('#ds-availability').hidden);
        await pick('#ds-catalog',1);await wait(()=>get('#ds-availability details'));
        qty('#ds-lines fieldset:last-child [name=qty]','4');
        check.sale=get('#ds-availability').textContent.includes('Faltan 2') &&
                   !get('#ds-availability').textContent.includes('Instalación');
        click('#ds-lines fieldset:last-child button');
        await wait(()=>get('#ds-availability').hidden);
        return check;
    })()""",viewport_width=width)
    assert all(result.values()), result
