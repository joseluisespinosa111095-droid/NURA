/* The owner brief replaces the short My Day request while Home is visible. */
window.NuraDaily = (() => {
    'use strict';
    const root = document.getElementById('executive-day');
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    const targets = new Set(['due','quotes','collections','cooling','recover','accepted']);
    let revision = 0, request, rollover;
    function clear() {
        revision++;
        request?.abort();
        request = null;
        clearTimeout(rollover);
        root.hidden = true;
        root.removeAttribute('aria-busy');
        root.replaceChildren();
    }
    function available() {
        return !document.hidden && BusinessInsights.onHome();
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
            if (available()) action();
            else clear();
        };
        return el;
    }
    function header(stamp, retry = false) {
        const row = node('header'), label = node('div');
        const title = node('h2',tr('Resumen del día','Daily briefing'));
        title.id = 'executive-day-title';
        label.append(title, node('small',stamp));
        row.append(label, button(retry ? tr('Reintentar','Retry') : tr('Actualizar','Refresh'), refresh));
        return row;
    }
    function render(data) {
        const counts = ['total','sales_today','sales_month','sales_prior','receipts_today','receipts_month',
            'balance','overdue','accepted','accepted_cents','follow_ups'];
        if (data.intent !== 'daily_brief' || data.currency !== 'MXN' || data.engine !== 'local' ||
            counts.some(k => !Number.isSafeInteger(data[k]) || data[k]<0) ||
            !Array.isArray(data.actions) || data.actions.length > 3 || data.actions.some(r =>
                !targets.has(r.target) || typeof r.title !== 'string' || typeof r.why !== 'string') ||
            (data.sales_change_bp !== null && !Number.isSafeInteger(data.sales_change_bp))) throw Error();

        const fmt = new Intl.NumberFormat(NuraI18n.getLocale(),{style:'currency',currency:'MXN',currencyDisplay:'narrowSymbol'});
        const cash = cents => fmt.format(cents/100);
        const body = document.createDocumentFragment();
        const stamp = new Date(data.as_of_utc).toLocaleString(NuraI18n.getLocale(),{
            day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:data.timezone
        });
        body.append(header('NURA Intelligence · '+stamp+' · MXN'));
        const metrics = node('div','','day-figures');
        function metric(title, value, note, click) {
            const box = button('',click);
            box.append(node('span',title), node('strong',value), node('small',note));
            metrics.append(box);
        }
        metric(tr('Ventas de hoy','Sales today'),cash(data.sales_today),
            tr('Mes · ','Month · ')+cash(data.sales_month), () => NuraSales.periodReport('sales','today'));
        metric(tr('Cobros de hoy','Collected today'),cash(data.receipts_today),
            tr('Mes · ','Month · ')+cash(data.receipts_month), () => NuraSales.periodReport('receipts','today'));
        metric(tr('Por cobrar','Outstanding'),cash(data.balance),
            tr('Vencido · ','Overdue · ')+cash(data.overdue), () => NuraSales.list(null,'pending'));
        metric(tr('Aceptadas sin venta','Accepted without sale'),String(data.accepted),
            tr('Potencial · ','Potential · ')+cash(data.accepted_cents), () => openPriorityQueue('accepted'));
        body.append(metrics);
        const trend = data.sales_change_bp === null ? tr('sin base porcentual','no baseline') :
            (data.sales_change_bp > 0 ? '+' : '') + (data.sales_change_bp/100).toFixed(2)+'%';
        body.append(node('p',tr('Ventas del mes · ','Month-to-date sales · ') + trend +
            tr(' frente al mismo tramo del mes anterior (',' vs. the same period last month (') +
            cash(data.sales_prior)+')','day-trend'));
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
        if (!data.actions.length) {
            priorities.append(node('p',tr('Sin pendientes en Tu Día.','No tasks in My Day.')));
        }
        const footer = node('footer');
        footer.append(node('span',tr('Citas y seguimientos · ','Appointments and follow-ups · ')+data.follow_ups),
            button(tr('Ver Tu Día','View My Day')+' ('+data.total+') →', () => openPriorityQueue('all')));
        body.append(priorities, footer);
        root.replaceChildren(body);
        const badge = document.getElementById('side-badge-daily-queue');
        badge.textContent = String(data.total);
        badge.classList.toggle('hidden', !data.total);
        // Re-read across a local date change, even when the browser is in another time zone.
        const day = new Intl.DateTimeFormat('en-CA',{timeZone:data.timezone});
        const date = day.format(new Date(data.as_of_utc));
        function checkDate() {
            if (!available()) return clear();
            if (day.format(new Date()) !== date) return refresh();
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
        const title = node('h2',tr('Preparando tu resumen…','Preparing your briefing…'));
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
            if (valid()) root.replaceChildren(header(tr('No pude verificar el resumen.','Could not verify the briefing.'),true));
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
    document.addEventListener('visibilitychange',refresh);
    window.addEventListener('pagehide',clear);
    window.addEventListener('pageshow',event => { if (event.persisted) refresh(); });
    new MutationObserver(() => {
        if (!root.hidden) refresh();
    }).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
    return {refresh,clear};
})();
