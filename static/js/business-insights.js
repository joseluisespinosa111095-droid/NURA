/* Owner results are transient. Never persist them in conversations or browser storage. */
window.BusinessInsights = (() => {
    'use strict';
    const panel = document.getElementById('business-insights');
    const questions = document.getElementById('insights-questions');
    const answer = document.getElementById('insights-answer');
    const catalog = [
        ['overview', '¿Cómo vamos este mes?', 'How are we doing this month?', 'review'],
        ['contact_plan', '¿A quién doy seguimiento hoy?', 'Who should I follow up with today?', 'contacts'],
        ['sales_mtd', '¿Cuánto vendí este mes?', 'How much did I sell this month?', 'sales'],
        ['receipts_mtd', '¿Cuánto cobré este mes?', 'How much did I collect this month?', 'receipts'],
        ['accepted_unconverted', '¿Qué cotizaciones aceptadas siguen sin venta?',
            'Which accepted quotes still have no sale?', 'quotes_to_review'],
        ['recent_customers', 'Dame un resumen de clientes recientes', 'Give me a summary of recent customers', 'customers']
    ];
    let revision = 0, pending, identity, lastTopic;
    function remember(topic) {
        lastTopic = eligible() && ['sales','receipts'].includes(topic) ?
            {topic, conv:currentConversationId, since:Date.now()} : null;
    }
    function topic() {
        return eligible() && lastTopic && lastTopic.conv===currentConversationId &&
            Date.now()-lastTopic.since < 300000 ? lastTopic.topic : undefined;
    }
    // Keep the session guard in memory only. A login in another tab rotates CSRF.
    function configure(user, csrf) {
        reset();
        identity = user && csrf ? {user, csrf, tenant:user.tenant_id, uid:user.id} : null;
    }
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    function node(tag, text) {
        const el = document.createElement(tag);
        el.textContent = text;
        return el;
    }
    function eligible(tab='ia') {
        return identity && currentUser === identity.user && getCookie('csrf_token') === identity.csrf &&
            currentUser.tenant_id === identity.tenant && currentUser.id === identity.uid &&
            currentUser.business_insights === true && currentUser.role === 'OWNER_ADMIN' &&
            !currentUser.is_superadmin && currentUser.is_active && hasModule('CORE') && hasModule('COMMERCE') &&
            document.getElementById('tab-'+tab).classList.contains('active');
    }
    function cancel() {
        revision++;
        lastTopic = null;
        pending?.abort();
        pending = null;
        answer.replaceChildren();
        document.querySelectorAll('#chat-messages [data-private-insight]').forEach(el => el.remove());
        answer.removeAttribute('aria-busy');
        for (const b of questions.children) b.setAttribute('aria-pressed', 'false');
    }
    // Ignore a late private answer after a tab switch, screen lock or session change.
    function beginChat() {
        cancel();
        const id = revision;
        return needsOwner => id === revision && !document.hidden &&
            document.getElementById('tab-ia').classList.contains('active') && (!needsOwner || eligible());
    }
    function reset(clearDaily=true) {
        if (clearDaily) window.NuraDaily?.clear();
        window.NuraContacts?.clear();
        cancel();
        panel.hidden = true;
        questions.replaceChildren();
    }
    function navigate(tab) {
        reset(tab !== 'home');
        if (tab !== 'ia' || !eligible()) return;
        document.getElementById('insights-title').textContent = tr('Mi negocio', 'My business');
        document.getElementById('insights-mode').textContent = tr('Solo lectura · MXN', 'Read only · MXN');
        for (const [intent, es, en, action] of catalog) {
            const button = node('button', tr(es, en));
            button.type = 'button';
            button.dataset.intent = intent;
            button.setAttribute('aria-pressed', 'false');
            button.setAttribute('aria-controls', 'insights-answer');
            button.onclick = () => ask(button, intent, action);
            questions.append(button);
        }
        panel.hidden = false;
    }
    // Match only the fixed shortcuts. No prompt, record or result is copied to Gemini.
    function selectPrompt(text) {
        if (panel.hidden || !eligible()) return false;
        const normalize = value => value.trim().toLowerCase().replace(/[.?!¿]/g, '').replace(/\s+/g, ' ');
        const key = normalize(text);
        const match = catalog.find(([, es, en]) => normalize(es) === key || normalize(en) === key);
        if (!match) return false;
        const button = questions.querySelector('[data-intent="' + match[0] + '"]');
        if (!button) return false;
        button.click();
        panel.scrollIntoView({block:'start'});
        return true;
    }
    function addAdvice(root, data) {
        if (!data.advice) return;
        const block = node('div','');
        block.className = 'insight-advice';
        const label = {
            selected: tr('Prioridad elegida por Gemini','Priority selected by Gemini'),
            limit: tr('Límite diario alcanzado · Sugerencia de NURA','Daily limit reached · NURA suggestion'),
            unavailable: tr('Gemini no disponible · Sugerencia de NURA','Gemini unavailable · NURA suggestion'),
            local: tr('Sugerencia de NURA','NURA suggestion')
        }[data.ai_status];
        block.append(node('strong',label),node('p',data.advice));
        if (Number.isInteger(data.remaining)) {
            block.append(node('small',data.remaining + tr(' de 20 análisis de IA disponibles hoy',' of 20 AI reviews left today')));
        }
        root.append(block);
    }
    function asOf(data) {
        return new Date(data.as_of_utc).toLocaleString(NuraI18n.getLocale(),
            {dateStyle:'medium',timeStyle:'short',timeZone:data.timezone})+' · '+data.timezone;
    }
    function showReview(data, valid) {
        if (!data.figures || data.currency!=='MXN' || typeof data.answer!=='string') throw new Error();
        const body=document.createDocumentFragment(), stats=data.figures;
        const cash = cents => {
            if (!Number.isSafeInteger(cents) || cents<0) throw new Error();
            return (cents/100).toLocaleString(NuraI18n.getLocale(), {style:'currency',currency:'MXN',currencyDisplay:'narrowSymbol'});
        };
        addAdvice(body, data);
        if (['overview','next_steps'].includes(data.intent)) {
            body.append(node('small',data.answer.split('\n')[0]));
            const grid=node('div','');
            grid.className='insight-summary';
            function amountCard(name, value, before, change) {
                const box=node('div','');
                box.append(node('span',name),node('strong',cash(value)));
                if (before != null) {
                    const diff=change===null ? tr('Sin base','No baseline') :
                        (change>0 ? '+' : '') + (change/100).toFixed(2)+'%';
                    box.append(node('small',diff+' · '+tr('Antes ','Prior ')+cash(before)));
                }
                grid.append(box);
            }
            amountCard(tr('Ventas','Sales')+' ('+stats.sales_count+')',stats.sales_cents,stats.sales_prior_cents,stats.sales_change_bp);
            amountCard(tr('Cobros','Receipts'),stats.receipts_cents,stats.receipts_prior_cents,stats.receipts_change_bp);
            amountCard(tr('Por cobrar','Outstanding'),stats.balance_cents);
            amountCard(tr('Vencido','Overdue'),stats.overdue_cents);
            body.append(grid);
            if (stats.ticket_cents!==null) body.append(node('p',tr('Ticket promedio · ','Average sale · ')+cash(stats.ticket_cents)));
            const rate=stats.conversion_bp===null ? '' : ' · '+(stats.conversion_bp/100).toFixed(2)+'%';
            body.append(node('p',stats.converted+tr(' de ',' of ')+stats.quotes+
                tr(' cotizaciones del mes con venta',' quotes created this month resulted in sales')+rate));
        } else {
            for (const line of data.answer.split('\n')) body.append(node('p',line));
        }
        body.append(node('small', data.source+' · '+asOf(data)));
        const nav=node('div','');
        nav.className='insight-nav';
        const options=[
            ['overview','Resumen','Summary'],['balances','Saldos','Balances'],
            ['products','Productos y servicios','Products and services'],['team','Equipo','Team'],
            ['conversion','Conversión','Conversion'],['compare_sales','Comparar ventas','Compare sales'],
            ['compare_receipts','Comparar cobros','Compare receipts'],
            ['next_steps','¿Qué me recomiendas?','What do you recommend?']
        ];
        for (const [key,es,en] of options) {
            if (key===data.intent) continue;
            const btn=node('button',tr(es,en));
            btn.type='button';
            btn.dataset.review=key;
            btn.onclick=()=>{
                if (!valid()) return;
                ask(questions.querySelector('[data-intent=overview]'),key,'review');
                answer.scrollIntoView({block:'start'});
            };
            nav.append(btn);
        }
        body.append(nav);
        if (data.intent!=='next_steps') body.append(node('small',tr(
            'Para recomendar, Gemini recibe tendencias y acciones posibles, sin nombres ni importes. Límite diario de 20 análisis por empresa.',
            'For recommendations, Gemini receives trends and possible actions without names or amounts. Up to 20 reviews per company each day.')));
        answer.replaceChildren(body);
    }
    function show(data, action, valid) {
        if (action==='contacts') return NuraContacts.show(answer,data,valid);
        if (action==='review') return showReview(data,valid);
        const quotes = action === 'quotes_to_review';
        const customers = action === 'customers';
        if (data.action !== action || typeof data.answer !== 'string' ||
            !Number.isSafeInteger(data.count) || data.count < 0) throw new Error();
        if (customers) {
            if (!Number.isSafeInteger(data.active_count) || data.active_count < 0 || data.active_count > data.count)
                throw new Error();
        } else if (data.currency !== 'MXN' || !Number.isSafeInteger(data.amount_cents) || data.amount_cents < 0) {
            throw new Error();
        }
        const cutoff = new Date(data.as_of_utc).toLocaleString(NuraI18n.getLocale(), {
            dateStyle:'medium', timeStyle:'short', timeZone:data.timezone
        });
        const source = customers ? tr('Clientes', 'Customers') : quotes ? tr('Tu Día', 'My Day') :
            action === 'sales' ? tr('Ventas', 'Sales') : tr('Recibos', 'Receipts');
        const body = document.createDocumentFragment();
        body.append(node('strong', data.answer));
        if (quotes && data.references.length) {
            const more = data.count - data.references.length;
            const suffix = more > 0 ? tr(' y '+more+' más', ' and '+more+' more') : '';
            body.append(node('p', data.references.join(' · ') + suffix));
        }
        body.append(node('small', source+' · '+cutoff+' · '+data.timezone));
        if (data.count > 0) {
            const label = customers ? tr('Abrir directorio', 'Open directory') : quotes ? tr('Ver cotizaciones', 'View quotes') :
                action === 'sales' ? tr('Ver ventas', 'View sales') : tr('Ver recibos', 'View receipts');
            const detail = node('button', label+' →');
            detail.type = 'button';
            detail.onclick = () => {
                if (!valid()) return;
                if (customers) switchTab('directory');
                else if (quotes) window.openPriorityQueue('accepted');
                else window.NuraSales.periodReport(action, 'month');
            };
            body.append(detail);
        }
        answer.replaceChildren(body);
    }
    async function ask(button, intent, action) {
        cancel();
        if (!eligible() || !questions.contains(button)) return reset();
        const id = revision, user = currentUser;
        const {csrf} = identity, locale = NuraI18n.currentLang;
        const valid = () => {
            if (id !== revision) return false;
            if (!eligible() || locale !== NuraI18n.currentLang) {
                reset();
                return false;
            }
            return true;
        };
        const controller = new AbortController();
        pending = controller;
        button.setAttribute('aria-pressed', 'true');
        answer.textContent = tr('Consultando…', 'Checking…');
        answer.setAttribute('aria-busy', 'true');
        const timeout = setTimeout(() => controller.abort(), 15000);
        try {
            const response = await fetch('/api/intelligence/ask', {
                method:'POST', credentials:'same-origin', cache:'no-store', signal:controller.signal,
                headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},
                body:JSON.stringify({intent, locale})
            });
            if (!valid()) return;
            if (response.status === 401) return mostrarAuthView();
            if (response.status === 403) {
                user.business_insights = false;
                reset();
                NuraUI.toast(tr('Acceso no disponible.', 'Access unavailable.'), {type:'error'});
                return;
            }
            if (!response.ok) throw new Error();
            const data = await response.json();
            if (!valid()) return;
            if (data.intent !== intent || controller.signal.aborted) throw new Error();
            show(data, action, valid);
            remember(action === 'review' ? intent.split('_')[1] : action);
        } catch {
            if (valid()) answer.textContent = tr('No pude verificar los datos. Vuelve a intentarlo.',
                'Could not verify the figure. Please try again.');
        } finally {
            clearTimeout(timeout);
            if (id === revision) {
                pending = null;
                answer.removeAttribute('aria-busy');
            }
        }
    }
    window.addEventListener('pagehide', reset);
    window.addEventListener('pageshow', e => { if (e.persisted) navigate('ia'); });
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) cancel();
        else if (!eligible()) reset();
    });
    new MutationObserver(() => {
        if (!panel.hidden) navigate('ia');
    }).observe(document.documentElement, {attributes:true, attributeFilter:['lang']});
    return {configure, navigate, reset, selectPrompt, beginChat, topic, remember, addAdvice, asOf,
        onProfile: () => eligible('directory'), onHome: () => eligible('home')};
})();
