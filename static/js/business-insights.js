/* Owner results are transient. Never persist them in conversations or browser storage. */
window.BusinessInsights = (() => {
    'use strict';
    const panel = document.getElementById('business-insights');
    const questions = document.getElementById('insights-questions');
    const answer = document.getElementById('insights-answer');
    const catalog = [
        ['sales_mtd', '¿Cuánto vendí este mes?', 'How much did I sell this month?', 'sales'],
        ['receipts_mtd', '¿Cuánto cobré este mes?', 'How much did I collect this month?', 'receipts'],
        ['accepted_unconverted', '¿Qué cotizaciones aceptadas siguen sin venta?',
            'Which accepted quotes still have no sale?', 'quotes_to_review'],
        ['recent_customers', 'Dame un resumen de clientes recientes', 'Give me a summary of recent customers', 'customers']
    ];
    let revision = 0, pending, identity;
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
    function eligible() {
        return identity && currentUser === identity.user && getCookie('csrf_token') === identity.csrf &&
            currentUser.tenant_id === identity.tenant && currentUser.id === identity.uid &&
            currentUser.business_insights === true && currentUser.role === 'OWNER_ADMIN' &&
            !currentUser.is_superadmin && currentUser.is_active && hasModule('CORE') && hasModule('COMMERCE') &&
            document.getElementById('tab-ia').classList.contains('active');
    }
    function cancel() {
        revision++;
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
    function reset() {
        cancel();
        panel.hidden = true;
        questions.replaceChildren();
    }
    function navigate(tab) {
        reset();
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
    function show(data, action, valid) {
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
    return {configure, navigate, reset, selectPrompt, beginChat};
})();
