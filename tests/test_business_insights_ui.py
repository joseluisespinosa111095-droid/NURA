"""Chrome checks against the real SPA with synthetic HTTP responses."""
from tests.test_broker_frontend import _run_cdp_eval

SETUP = """
    const by = selector => document.querySelector(selector);
    const user = {business_insights:true, id:17, tenant_id:3, role:'OWNER_ADMIN',
        is_active:true, enabled_modules:['CORE','COMMERCE'], crm_timezone:'America/Tijuana'};
    const panel = by('#business-insights'), result = by('#insights-answer');
    const button = name => by('#insights-questions [data-intent="'+name+'"]');
    const requests = [];
    const sale = {intent:'sales_mtd',action:'sales',answer:'Ventas $8,000',amount_cents:800000,
        as_of_utc:'2026-12-28T18:00:00Z',timezone:user.crm_timezone,currency:'MXN',count:2,references:[]};
    const receipt = {...sale,intent:'receipts_mtd',action:'receipts',answer:'Cobros $7,000',amount_cents:700000};
    const pending = {...sale,intent:'accepted_unconverted',action:'quotes_to_review',
        answer:'Aceptadas sin venta',count:1,references:['COT-002 <em>demo</em>']};
    const queue = {enabled_modules:user.enabled_modules, suggestions:[
        {entity_type:'accepted',entity_id:2,customer_id:3,reference_code:'COT-002',amount_cents:5000,client_name:'A'},
        {entity_type:'expiry',entity_id:3,customer_id:4,reference_code:'COT-003',amount_cents:4000,client_name:'B'}
    ],priorities:[{key:'accepted:2',reason:'attended'},{key:'expiry:3',reason:'expiry'}]};
    const tick = () => new Promise(resolve => setTimeout(resolve, 10));
    async function until(condition) {
        for (let i=0; i<80 && !condition(); i++) await tick();
        if (!condition()) throw new Error('Expected UI transition');
    }
    const finished = () => until(() => !result.hasAttribute('aria-busy'));
    let reply = body => Response.json([sale,receipt,pending].find(row=>row.intent===body.intent));
    window.fetch = async (url, opts={}) => {
        if (opts.method==='POST') requests.push({url,opts});
        if (url==='/api/intelligence/ask') return reply(JSON.parse(opts.body));
        if (url==='/api/daily-queue') return Response.json(queue);
        if (url==='/api/conversations') return Response.json([]);
        return Response.json({items:[],total:0});
    };
    const start = () => {
        currentUser = user;
        document.cookie='csrf_token=fixture; path=/';
        BusinessInsights.configure(user,'fixture');
        by('#app-view').classList.remove('hidden');
        switchTab('ia');
    };
    NuraI18n.currentLang='es';
    start();
"""


def test_mobile_owner_answers_details_and_no_history():
    result = _run_cdp_eval("(async()=>{" + SETUP + """
        const fits = !panel.hidden && panel.offsetWidth > 0 && panel.scrollWidth<=panel.clientWidth+1 &&
            [...panel.querySelectorAll('button')].every(b=>b.offsetHeight>=44);
        const detail = [];
        NuraSales.periodReport=(...args)=>detail.push(args.join('/'));
        button('sales_mtd').click();
        await finished();
        const saleShown = result.textContent.includes('8,000') && result.textContent.includes('Tijuana');
        by('#insights-answer button').click();
        button('receipts_mtd').click();
        await finished();
        by('#insights-answer button').click();
        const reports = detail.join(',')==='sales/month,receipts/month';
        button('accepted_unconverted').click();
        await finished();
        const safe = result.textContent.includes('COT-002') && !by('#insights-answer em') &&
            !by('#chat-messages').textContent.includes('COT-002');
        by('#insights-answer button').click();
        await until(()=>by('#dq-ranked').textContent.includes('COT-002'));
        const acceptedOnly = !by('#dq-ranked').textContent.includes('COT-003') &&
            !!by('#dq-filters [data-filter=accepted][aria-pressed=true]') && !result.textContent;
        const isolated = requests.length===3 && requests.every(({url,opts})=>
            url==='/api/intelligence/ask' && opts.headers['X-CSRF-Token']==='fixture' &&
            opts.cache==='no-store' && Object.keys(JSON.parse(opts.body)).sort().join(',')==='intent,locale');
        return {fits, saleShown, reports, safe, acceptedOnly, isolated};
    })()""", viewport_width=390)
    assert result and all(result.values()), result


def test_desktop_session_reset_stale_answers_and_failures():
    result = _run_cdp_eval("(async()=>{" + SETUP + """
        let finish;
        reply = () => new Promise(resolve => {finish=resolve;});
        button('sales_mtd').click();
        currentUser = {...user,id:22,tenant_id:4};
        BusinessInsights.configure(currentUser,'fixture');
        switchTab('ia');
        reply = () => Response.json(receipt);
        button('receipts_mtd').click();
        await finished();
        finish(Response.json(sale));
        await tick();
        const fresh = result.textContent.includes('7,000') && !result.textContent.includes('8,000');
        reply = () => new Response(null,{status:503});
        button('sales_mtd').click();
        await finished();
        const failed = result.textContent.includes('verificar') && !result.textContent.includes('7,000');
        reply = () => Response.json({...sale,count:0,amount_cents:0,answer:'No sales'});
        NuraI18n.currentLang='en';
        switchTab('ia');
        button('sales_mtd').click();
        await finished();
        const empty = result.textContent.includes('No sales') && !by('#insights-answer button') &&
            by('#insights-title').textContent==='My business';
        reply = () => new Response(null,{status:403});
        button('sales_mtd').click();
        await finished();
        const revoked = panel.hidden && !result.textContent;
        start();
        currentUser.role='SALES_AGENT';
        switchTab('ia');
        const agent = panel.hidden;
        currentUser.role='OWNER_ADMIN';
        currentUser.business_insights=false;
        switchTab('ia');
        const disabled = panel.hidden;
        currentUser.business_insights=true;
        switchTab('ia');
        const count=requests.length;
        document.cookie='csrf_token=changed; path=/';
        button('sales_mtd').click();
        const rotated = panel.hidden && requests.length===count;
        start();
        mostrarAuthView();
        const logout = panel.hidden && !result.textContent && !by('#insights-questions button');
        return {fresh, failed, empty, revoked, agent, disabled, rotated, logout};
    })()""")
    assert result and all(result.values()), result
