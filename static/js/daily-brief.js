/* Shared commercial Home. Only the private owner flow can request Intelligence. */
window.NuraDaily = (() => {
    'use strict';
    const root = document.getElementById('executive-day');
    const report = document.getElementById('executive-sales');
    let fillDetails, ordinaryUser, taskSummary, queueRows;
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    const targets = new Set(['due','quotes','collections','cooling','recover','accepted']);
    let revision = 0, request, rollover;
    function clear() {
        ordinaryUser = taskSummary = queueRows = undefined;
        revision++;
        request?.abort();
        request = null;
        clearTimeout(rollover);
        delete root.dataset.ready;
        fillDetails = undefined;
        report.hidden = true;
        report.replaceChildren();
        root.hidden = true;
        root.removeAttribute('aria-busy');
        root.replaceChildren();
    }
    function available() {
        return !document.hidden && BusinessInsights.onHome();
    }
    function standardHome(user) {
        return !!user && user === currentUser && !user.business_insights && !user.is_superadmin &&
            user.is_active !== false && hasModule('COMMERCE',user) && hasModule('CORE',user) &&
            document.getElementById('tab-home').classList.contains('active') && !document.hidden;
    }
    function canReadSummary() {
        return ordinaryUser ? standardHome(ordinaryUser) : available();
    }
    function node(tag, text = '', cls = '') {
        const el = document.createElement(tag);
        el.textContent = text;
        if (cls) el.className = cls;
        return el;
    }
    function button(text, action, cls = '') {
        const el = node('button',text,cls);
        const id = revision;
        el.type = 'button';
        el.onclick = () => {
            if (id !== revision) return;
            if (canReadSummary()) action();
            else clear();
        };
        return el;
    }
    function link(title, value, click, cls = 'day-row') {
        const row = button('',click,cls);
        const arrow = node('span','›');
        arrow.setAttribute('aria-hidden','true');
        row.append(node('span',title),node('strong',value),arrow);
        return row;
    }
    function header(title, action, text) {
        const row = node('header');
        const label = node('h2',title);
        label.id = 'executive-day-title';
        row.append(label,button(text,action));
        return row;
    }
    function sales(data, stamp) {
        const currency = digits => new Intl.NumberFormat(NuraI18n.getLocale(),{
            style:'currency',currency:'MXN',currencyDisplay:'narrowSymbol',minimumFractionDigits:digits,maximumFractionDigits:digits
        });
        const whole = currency(0), precise = currency(2);
        const cash = cents => Number.isSafeInteger(cents) ? (cents%100 ? precise : whole).format(cents/100) : '—';
        const body = document.createDocumentFragment();
        const head = node('header'), heading = node('h2',tr('Resumen comercial','Sales overview'));
        heading.id = 'executive-sales-title';
        const toggle = node('div','','day-toggle');
        toggle.setAttribute('role','group');
        toggle.setAttribute('aria-label',tr('Periodo de ventas y cobros','Sales and receipts period'));
        const metrics = node('div','','day-figures');
        metrics.setAttribute('aria-live','polite');
        const trend = node('p','','day-trend');
        const today = button(tr('Hoy','Today'), () => select('today'));
        const month = button(tr('Este mes','This month'), () => select('month'));
        function select(period) {
            const m = period === 'month';
            today.setAttribute('aria-pressed', String(!m));
            month.setAttribute('aria-pressed', String(m));
            const metric = (key, title, value) => {
                const tile = button('',() => NuraSales.periodReport(key, period));
                tile.append(node('span', title+' · MXN'), node('strong',cash(value)));
                return tile;
            };
            metrics.replaceChildren(
                metric('sales', tr('Ventas','Sales'),m ? data.sales_month : data.sales_today),
                metric('receipts',tr('Cobros','Receipts'),m ? data.receipts_month : data.receipts_today));
            trend.hidden = !m || !data.sales_prior || data.sales_change_bp === null;
            trend.textContent = '';
            if (!trend.hidden) {
                const change = data.sales_change_bp;
                const pct = new Intl.NumberFormat(NuraI18n.getLocale(),{
                    style:'percent',maximumFractionDigits:2,signDisplay:'exceptZero'
                }).format(change/10000);
                trend.append(node('strong',tr('Ventas ','Sales ')+pct),
                    document.createTextNode(tr(' frente al mismo periodo del mes anterior (',' vs. the same period last month (')+
                        cash(data.sales_prior)+')'));
            }
        }
        select('today');
        toggle.append(today,month);
        head.append(heading,toggle);
        body.append(head,metrics,trend,node('h3',tr('Saldos actuales · MXN','Current balances · MXN')));
        body.append(link(tr('Por cobrar','Outstanding'),cash(data.balance),()=>NuraSales.list(null,'pending')));
        if (data.overdue) body.append(link(tr('Incluye saldo vencido','Includes overdue balance'),cash(data.overdue),
            ()=>NuraSales.list(null,'overdue'),'day-row day-overdue'));
        const pipeline = node('div');
        const details = node('details');
        const summary = node('summary',tr('Ver detalle comercial','View sales details'));
        const extra = node('div');
        details.append(summary);
        if (data.accepted) {
            details.append(link(tr('Aceptadas sin venta','Accepted without sale')+' · '+data.accepted,
                cash(data.accepted_cents)+tr(' potenciales',' potential'),()=>openPriorityQueue('accepted')));
        }
        details.append(extra);
        const footer = node('footer');
        footer.append(node('small',tr('Actualizado · ','Updated · ')+stamp),
            button(tr('Actualizar','Refresh'),()=>loadDashboardSummary()));
        body.append(pipeline,details,footer);
        // Quotes and counts can finish loading before or after the private briefing.
        fillDetails = () => {
            const info = NuraHome.breakdown();
            const count = n => Number.isSafeInteger(n) && n >= 0;
            const money = n => Number.isFinite(n) && count(Math.round(n*100));
            pipeline.replaceChildren();
            extra.replaceChildren();
            if (!info) {
                extra.append(node('small',tr('Detalle comercial no disponible.','Sales details unavailable.')));
                return;
            }
            if (money(info.pipeline)) pipeline.append(link(tr('Cotizaciones abiertas','Open quotes') +
                (count(info.open) ? ' · '+info.open : ''),cash(Math.round(info.pipeline*100)),()=>NuraHome.openQuotes('open')));
            const add = (title,value,fn) => {
                if (count(value)) extra.append(link(title,String(value),fn));
            };
            if (info.received === data.receipts_today && info.payments) {
                add(tr('Pagos de hoy','Payments today'),info.payments,()=>NuraSales.periodReport('receipts','today'));
            }
            if (info.balance === data.balance && data.balance) {
                add(tr('Clientes con saldo','Customers with balance'),info.customers,()=>NuraSales.list(null,'pending'));
            }
            if (info.overdue === data.overdue && data.overdue) {
                add(tr('Clientes con atraso','Overdue customers'),info.overdueCustomers,()=>NuraSales.list(null,'overdue'));
                add(tr('Mensualidades vencidas','Overdue installments'),info.installments,()=>NuraSales.list(null,'overdue'));
            }
            if (money(info.won)) extra.append(link(tr('Cotizaciones aceptadas este mes','Quotes accepted this month'),
                cash(Math.round(info.won*100)),()=>NuraHome.openQuotes('won_month')));
            if (info.quotes) add(tr('Cotizaciones por seguir','Quotes due for follow-up'),info.quotes,()=>openPriorityQueue('quotes'));
            const calls = () => { switchTab('leads'); switchLeadsSubView('call-list'); };
            if (info.today) add(tr('Llamadas de hoy','Calls today'),info.today,calls);
            if (info.late) add(tr('Llamadas vencidas','Overdue calls'),info.late,calls);
            add(tr('Clientes activos','Active customers'),info.active,()=>switchTab('directory'));
            add(tr('Oportunidades abiertas','Open opportunities'),info.leads,()=>switchTab('leads'));
        };
        fillDetails();
        report.replaceChildren(body);
        report.hidden = false;
    }
    function updateTasks(brief) {
        if (!taskSummary || !standardHome(ordinaryUser)) return;
        taskSummary.textContent = !brief?.total ? '' :
            brief.total === 1 ? tr('1 pendiente','1 task') : brief.total + tr(' pendientes',' tasks');
        queueRows.replaceChildren();
        for (const [key,label,target] of [
            ['accepted',tr('Aceptadas sin venta','Accepted without sale'),'accepted'],
            ['expiring',tr('Cotizaciones por vencer','Expiring quotes'),'quotes'],
            ['recover',tr('Retomar contacto','Reconnect'),'recover']
        ]) {
            if (brief?.[key] > 0) queueRows.append(countRow(label,brief[key],()=>openPriorityQueue(target)));
        }
    }
    function countRow(title,value,action) {
        const item=button('',action);
        item.append(node('b',Number.isInteger(value)?String(value):'—'),node('strong',title),node('span','›'));
        return item;
    }
    function standard(user,core,data,brief) {
        if (!standardHome(user) || !data.sales) return false;
        clear();
        ordinaryUser = user;
        const s = data.sales;
        const head = header(tr('Tu Día','My Day'),()=>openPriorityQueue('all'),tr('Ver todo','View all')+' →');
        taskSummary = node('span');
        head.firstChild.append(taskSummary);
        queueRows = node('div','','day-focus day-counts');
        updateTasks(brief);
        const list = node('div','','day-focus day-counts');
        const calls = () => { switchTab('leads'); switchLeadsSubView('call-list'); };
        const rows = [
            [tr('Mensualidades vencidas','Overdue installments'),s.overdue_installments,()=>NuraSales.list(null,'overdue')],
            [tr('Cotizaciones por seguir','Quotes due for follow-up'),data.follow_ups_due,()=>openPriorityQueue('quotes')],
            [tr('Llamadas de hoy','Calls today'),core.call_list_today,calls],
            [tr('Llamadas vencidas','Overdue calls'),core.call_list_overdue,calls]
        ];
        for (const row of rows) list.append(countRow(...row));
        const stamp = new Date(data.local_time || Date.now()).toLocaleString(NuraI18n.getLocale(),{
            day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:user.crm_timezone || undefined
        });
        sales({sales_today:s.sold_today, sales_month:s.sold_month,
            receipts_today:s.received_today, receipts_month:s.received_month,
            balance:s.balance, overdue:s.overdue},stamp);
        root.replaceChildren(head,queueRows,list);
        root.dataset.ready='true';
        root.hidden=false;
        return true;
    }
    function updateDetails() {
        if (fillDetails && available()) fillDetails();
    }
    function render(data) {
        const counts = ['total','sales_today','sales_month','sales_prior','receipts_today','receipts_month',
            'balance','overdue','accepted','accepted_cents','follow_ups'];
        if (data.intent !== 'daily_brief' || data.currency !== 'MXN' || data.engine !== 'local' ||
            counts.some(k => !Number.isSafeInteger(data[k]) || data[k]<0) ||
            !Array.isArray(data.actions) || data.actions.length > 3 || data.actions.some(r =>
                !targets.has(r.target) || typeof r.title !== 'string' || typeof r.why !== 'string') ||
            (data.sales_change_bp !== null && !Number.isSafeInteger(data.sales_change_bp))) throw Error();

        const body = document.createDocumentFragment();
        const stamp = new Date(data.as_of_utc).toLocaleString(NuraI18n.getLocale(),{
            day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:data.timezone
        });
        const head = header(tr('Tu Día','My Day'),()=>openPriorityQueue('all'),tr('Ver todo','View all')+' →');
        if (data.actions.length) head.firstChild.append(node('span','NURA Intelligence'));
        body.append(head);
        const priorities = node('div','','day-focus');
        data.actions.forEach((row,i) => {
            const item = button('', () => openPriorityQueue(row.target));
            const label = node('span');
            label.append(node('strong',row.title),node('small',row.why));
            const arrow = node('span','›');
            arrow.setAttribute('aria-hidden','true');
            item.append(node('b',String(i+1)),label,arrow);
            priorities.append(item);
        });
        if (!data.actions.length) priorities.append(node('p',tr('Sin pendientes','No tasks')));
        body.append(priorities);
        sales(data,stamp);
        root.replaceChildren(body);
        root.dataset.ready = 'true';
        const badge = document.getElementById('side-badge-daily-queue');
        badge.textContent = String(data.total);
        badge.classList.toggle('hidden', !data.total);
        // Re-read across a local date change, even when the browser is in another time zone.
        const day = new Intl.DateTimeFormat('en-CA',{timeZone:data.timezone});
        const date = day.format(new Date(data.as_of_utc));
        function checkDate() {
            if (!available()) return clear();
            if (day.format(new Date()) !== date) return loadDashboardSummary();
            rollover = setTimeout(checkDate,60000);
        }
        rollover = setTimeout(checkDate,60000);
    }
    async function load() {
        const id = revision, user = currentUser, locale = NuraI18n.currentLang;
        const valid = () => id === revision && user === currentUser && available() && locale === NuraI18n.currentLang;
        const controller = request = new AbortController();
        const timeout = setTimeout(() => controller.abort(),15000);
        root.hidden = false;
        root.setAttribute('aria-busy','true');
        const title = node('h2',tr('Cargando prioridades…','Loading priorities…'));
        title.id = 'executive-day-title';
        root.append(title);
        try {
            const response = await fetch('/api/intelligence/ask',{
                method:'POST', cache:'no-store', credentials:'same-origin', signal:controller.signal,
                headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
                body:JSON.stringify({intent:'daily_brief',locale})
            });
            if (!valid()) return;
            if (response.status === 401) return mostrarAuthView();
            if (response.status === 403) return clear();
            if (!response.ok) throw Error();
            const data = await response.json();
            if (valid()) render(data);
        } catch {
            if (valid()) root.replaceChildren(header(tr('Prioridades no disponibles','Priorities unavailable'),refresh,tr('Reintentar','Retry')));
        } finally {
            clearTimeout(timeout);
            if (id === revision) {
                request = null;
                root.removeAttribute('aria-busy');
                if (!valid()) clear();
            }
        }
    }
    function refresh() {
        clear();
        if (!available()) return false;
        load();
        return true;
    }
    // Refresh the appointment list and the ordinary breakdown too, including after a date change.
    function resume() {
        if (available() || standardHome(currentUser)) loadDashboardSummary();
        else {
            clear();
            window.NuraHome?.clearProgress();
        }
    }
    document.addEventListener('visibilitychange',resume);
    window.addEventListener('pagehide',()=>{clear();window.NuraHome?.clearProgress();});
    window.addEventListener('pageshow',event => { if (event.persisted) resume(); });
    new MutationObserver(() => {
        if (!root.hidden && !ordinaryUser) refresh();
    }).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
    return {refresh,clear,updateDetails,standard,updateTasks,canReadSummary};
})();
