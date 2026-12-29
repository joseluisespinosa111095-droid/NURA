/* Local coaching. Messages are editable and can only be copied by an explicit click. */
window.NuraContacts = (() => {
    'use strict';
    const tr = (es, en) => NuraI18n.currentLang === 'es' ? es : en;
    function element(tag, value='', cls='') {
        const el = document.createElement(tag);
        el.textContent = value;
        if (cls) el.className = cls;
        if (tag === 'button') el.type = 'button';
        return el;
    }
    function draftEditor(text, valid) {
        const details = element('details');
        const label = element('label',tr('Revisa y edita el borrador','Review and edit the draft'));
        const field = element('textarea');
        field.rows = 4;
        field.maxLength = 1500;
        field.spellcheck = false;
        field.autocomplete = 'off';
        field.value = text;
        label.append(field);
        const copy = element('button',tr('Copiar texto','Copy text'));
        const status = element('small',tr('Solo se copia. Tú decides si lo envías.','Copy only. You decide whether to send it.'));
        status.setAttribute('role','status');
        field.oninput = () => {
            status.textContent = '';
            copy.disabled = !field.value.trim();
        };
        copy.onclick = async () => {
            if (!valid() || !field.value.trim()) return;
            try {
                await navigator.clipboard.writeText(field.value.trim());
                if (valid()) status.textContent = tr('Texto copiado','Text copied');
            } catch {
                if (!valid()) return;
                field.select();
                status.textContent = tr('Selecciona Copiar en tu dispositivo.','Choose Copy on your device.');
            }
        };
        details.append(element('summary',tr('Ver borrador','View draft')),label,copy,status);
        return details;
    }

    function show(root, data, valid, contact=null) {
        if (data.engine !== 'local' || data.intent !== 'contact_plan' ||
            !Array.isArray(data.items) || data.items.length > (contact ? 1 : 5)) throw Error();
        const block = element('div','','contact-plan');
        const current = () => block.isConnected && !document.hidden && valid();
        block.append(element('strong',contact ? tr('Cómo abordarlo','How to follow up') :
            tr('Contactos prioritarios','Priority contacts'),'cp-heading'));
        if (!data.items.length) {
            block.append(element('p',data.answer || tr('Sin seguimientos pendientes.','No pending follow-ups.')));
        }
        for (const [i,row] of data.items.entries()) {
            if (!['customer','lead'].includes(row.kind) || !Number.isSafeInteger(row.id) || row.id < 1 ||
                (contact && (contact.kind!==row.kind || contact.id!==row.id)) ||
                ![row.name,row.title,row.evidence,row.approach].every(s=>typeof s==='string')) throw Error();
            const card = element('article');
            if (!contact) {
                const open = element('button','','cp-person');
                open.append(element('b',String(i+1)),element('span',row.name),
                    element('span',tr('Ver ficha →','View profile →')));
                open.onclick = () => { if (current()) Directory.open(row.kind,row.id); };
                card.append(open);
            }
            card.append(element('strong',row.title), element('p',row.evidence,'cp-why'),
                element('p',row.approach));
            if (row.draft) card.append(draftEditor(row.draft,current));
            block.append(card);
        }
        block.append(element('small',tr('Tu Día y Clientes · ','My Day and Customers · ')+BusinessInsights.asOf(data)));
        root.replaceChildren(block);
    }

    let active;
    function clear() {
        if (!active) return;
        const {box, trigger, controller} = active;
        active = null;
        controller.abort();
        box.replaceChildren();
        box.hidden = true;
        box.removeAttribute('aria-busy');
        trigger.setAttribute('aria-expanded','false');
    }
    async function toggle(trigger, box, contact, isCurrent) {
        if (active) return clear();
        if (!isCurrent() || !BusinessInsights.onProfile() || document.hidden) return;
        const controller = new AbortController();
        const locale = NuraI18n.currentLang;
        active = {trigger, box, controller};
        const valid = () => active?.controller===controller && box.isConnected && isCurrent() &&
            locale===NuraI18n.currentLang && !document.hidden && BusinessInsights.onProfile();
        trigger.setAttribute('aria-expanded','true');
        box.hidden = false;
        box.setAttribute('aria-busy','true');
        box.textContent = tr('Revisando el seguimiento…','Checking follow-up…');
        const timer = setTimeout(()=>controller.abort(),15000);
        try {
            const res = await fetch('/api/intelligence/ask',{
                method:'POST', credentials:'same-origin', cache:'no-store', signal:controller.signal,
                headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
                body:JSON.stringify({intent:'contact_plan',locale,contact})
            });
            if (!valid()) return;
            if (res.status===401) return mostrarAuthView();
            if (res.status===403) return clear();
            if (!res.ok) throw Error();
            const data = await res.json();
            if (valid()) show(box,data,valid,contact);
        } catch {
            if (valid()) {
                const retry = element('button',tr('No pude verificar los datos. Reintentar','Could not verify. Retry'));
                retry.onclick=()=>{
                    if (!valid()) return;
                    clear();
                    toggle(trigger,box,contact,isCurrent);
                };
                box.replaceChildren(retry);
            }
        } finally {
            clearTimeout(timer);
            if (active?.controller===controller) {
                box.removeAttribute('aria-busy');
                if (!valid()) clear();
            }
        }
    }
    window.addEventListener('pagehide',clear);
    document.addEventListener('visibilitychange',()=>{ if (document.hidden) clear(); });
    return {show,toggle,clear};
})();
