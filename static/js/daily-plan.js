/* Tu Día: today's ranked queue stays in 12-daily-queue. Other views load on demand. */
window.DailyPlan = (() => {
    const get = id => document.getElementById(id);
    const tr = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const tabs = get('dq-views'), panel = get('dq-plan'), sheet = get('dq-sheet');
    const notice = get('dq-notice');
    let view = 'today', sequence = 0, session = 0, noticeTimer;
    const when = iso => new Date(iso).toLocaleString(NuraI18n.getLocale(), {
        dateStyle:'medium', timeStyle:'short', timeZone:currentUser?.crm_timezone
    });
    const button = (text, click) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.textContent = text;
        b.onclick = click;
        return b;
    };
    function labels() {
        const labels = {today:tr('Hoy','Today'), upcoming:tr('Próximos','Upcoming'),
            completed:tr('Completados','Completed')};
        for (const b of tabs.children) {
            b.textContent = labels[b.dataset.view];
            b.setAttribute('aria-pressed',String(view === b.dataset.view));
        }
    }
    function select(next) {
        view = next;
        ++sequence;
        panel.replaceChildren();
        panel.hidden = view === 'today';
        get('tab-daily-queue').classList.toggle('dq-alt', !panel.hidden);
        labels();
    }
    tabs.onclick = e => {
        const next = e.target.dataset.view;
        if (!next || view === next) return;
        select(next);
        if (next === 'today') loadDailyQueue();
        else refresh();
    };

    function card(row) {
        const done = view === 'completed';
        const meeting = row.activity_type === 'MEETING';
        const labels = {
            attended:meeting ? tr('Cita atendida','Attended') : tr('Llamada realizada','Completed call'),
            no_show:meeting ? tr('No asistió','No show') : tr('Sin respuesta','No answer'),
            contact:tr('Llamada realizada','Completed call'), no_answer:tr('No contestó','No answer'),
            CONTACT_ATTEMPTED:tr('No contestó','No answer'),
            closed_won:tr('Cotización aceptada','Accepted quote'),
            closed_lost:tr('Cotización rechazada','Declined quote'), LOST:tr('Sin interés','Not interested')
        };
        const type = row.entity_type;
        const activity = meeting ? tr('Cita','Appointment') :
            type === 'deal' ? tr('Cotización','Quote') : tr('Llamada','Call');
        const title = done ? labels[row.outcome] || (type === 'deal' || row.stage === 'LOST' ? labels[row.stage] : null)
            || tr('Resultado guardado','Result saved') : activity;
        const el = document.createElement('article');
        el.className = 'fintech-card dq-task dq-entry';
        const content = document.createElement('div');
        const name = document.createElement('strong');
        name.textContent = row.client_name || (type === 'loan' ? tr('Crédito','Loan') :
            type === 'broker_case' ? tr('Expediente','Case') : activity) + ' #' + row.entity_id;
        const stamp = document.createElement('p');
        stamp.className = 'dq-time';
        stamp.textContent = [title, row.reference_code, when(done ? row.at : row.next_action_at)].filter(Boolean).join(' · ');
        content.append(name,stamp);
        if (done && row.next_action_at) {
            const next = document.createElement('p');
            next.textContent = tr('Al guardar, próximo seguimiento · ','Next when saved · ') + when(row.next_action_at);
            content.append(next);
        } else if (!done && row.last_note) {
            const note = document.createElement('p');
            note.className = 'dq-preview';
            note.textContent = row.last_note;
            content.append(note);
        }
        el.append(content);
        if (!done && meeting) {
            el.append(button(tr('Abrir agenda','Open calendar'), () => switchTab('calendar')));
        } else if (!done && canPlan(row)) {
            el.append(button(tr('Cambiar fecha','Change date'), () => open(row)));
        }
        return el;
    }

    async function refresh(offset = 0) {
        if (view === 'today') return;
        const request = ++sequence;
        const state = document.createElement('p');
        state.setAttribute('role','status');
        state.textContent = tr('Cargando…','Loading…');
        if (!offset) panel.replaceChildren();
        panel.append(state);
        try {
            const res = await fetch('/api/daily-queue/plan/' + view + '?offset=' + offset);
            if (request !== sequence) return;
            if (res.status === 401) return mostrarAuthView();
            if (!res.ok) throw Error();
            const data = await res.json();
            if (request !== sequence) return;
            state.remove();
            if (!offset) {
                const h = document.createElement('h3');
                h.textContent = view === 'upcoming' ?
                    tr('A partir de mañana','From tomorrow') : tr('Mis resultados y citas de hoy','My results and appointments today');
                panel.append(h);
            }
            if (!data.items.length && !offset) {
                state.textContent = view === 'upcoming' ? tr('Sin seguimientos futuros.','No upcoming follow-ups.') :
                    tr('Tus resultados aparecerán aquí.','Your results will appear here.');
                panel.append(state);
            }
            panel.append(...data.items.map(card));
            if (data.more) panel.append(button(tr('Ver más','More'), e => {
                e.currentTarget.remove();
                refresh(offset + data.items.length);
            }));
        } catch {
            if (request !== sequence) return;
            state.textContent = tr('No se pudo cargar la lista. ','Unable to load list. ');
            state.append(button(tr('Reintentar','Retry'), () => {state.remove(); refresh(offset);}));
        }
    }

    function canPlan(row) {
        return ['lead','customer','deal'].includes(row.entity_type) && row.activity_type !== 'MEETING'
            && !row.assigned_user_id && !row.calendar_linked && (row.entity_type === 'customer'
            ? !!row.interaction_id : currentUser.role !== 'OPERATIONS_OFFICER');
    }

    function feedback(text, undo) {
        clearTimeout(noticeTimer);
        notice.replaceChildren(document.createTextNode(text));
        if (undo) notice.append(button(tr('Deshacer fecha','Undo date'), undo));
        notice.hidden = false;
        noticeTimer = setTimeout(() => {notice.hidden = true; notice.replaceChildren();}, 15000);
    }

    async function save(row, body, submit, error, endpoint = 'plan') {
        if (submit.disabled) return;
        const owner = session;
        submit.disabled = true;
        error.textContent = '';
        try {
            const res = await fetch('/api/daily-queue/' + row.entity_type + '/' + Number(row.entity_id) + '/' + endpoint, {
                method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token') || ''},
                body:JSON.stringify(body)
            });
            if (owner !== session) return;
            if (res.status === 401) return mostrarAuthView();
            const data = await res.json();
            if (owner !== session) return;
            if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : tr('Revisa la fecha.','Check the date.'));
            if (sheet.open && sheet.contains(submit)) sheet.close();
            const undo = data.undo_id ? e => save(row, {
                mode:'undo', undo_id:data.undo_id, expected_at:data.next_action_at, interaction_id:data.interaction_id
            }, e.currentTarget, notice) : null;
            feedback((body.mode === 'undo' ? tr('Fecha restaurada','Date restored') :
                tr('Seguimiento guardado','Follow-up saved')) + (data.next_action_at ? ' · ' + when(data.next_action_at) : ''), undo);
            loadDailyQueue();
            window.loadCrmCalendar?.();
            window.loadDashboardTodayAppointments?.();
            window.loadDashboardSummary?.();
            if (row.entity_type === 'deal') window.loadCommerceQuotes?.();
        } catch (err) {
            if (owner !== session) return;
            const msg = err.message || tr('No se pudo guardar.','Unable to save.');
            if (error === notice) feedback(msg);
            else error.textContent = msg;
        } finally { submit.disabled = false; }
    }

    function open(row, postpone = false) {
        if (!canPlan(row) || sheet.open) return;
        const future = view === 'upcoming';
        const dateOnly = future || postpone;
        const lead = row.entity_type === 'lead', deal = row.entity_type === 'deal';
        const early = lead && ['NEW','CONTACT_ATTEMPTED','CONTACTED'].includes(row.stage_or_status);
        const title = dateOnly ? tr('Cambiar fecha','Change date') : tr('Registrar seguimiento','Log follow-up');
        sheet.innerHTML = `<form class="dq-editor">
            <h2 id="dq-sheet-heading">${title}</h2>
            <strong></strong>
            <div class="dq-days"></div>
            <label class="dq-date">${tr('Fecha y hora','Date and time')} <small></small>
                <input type="datetime-local" name="at" required></label>
            <label ${dateOnly?'hidden':''}>${tr('Resultado','Outcome')}
                <select name="mode"></select></label>
            <p class="dq-postpone" hidden>${tr('Solo cambia la fecha. No se registra contacto.','Only the date changes. No contact is logged.')}</p>
            <label class="dq-note">${tr('Nota opcional','Optional note')}
                <textarea rows="2" name="memo" maxlength="2000"></textarea></label>
            <p role="alert"></p>
            <div class="dq-buttons"><button type="button">${tr('Cancelar','Cancel')}</button>
                <button type="submit" class="btn-primary">${tr('Guardar','Save')}</button></div>
        </form>`;
        const form = sheet.querySelector('form'), fields = form.elements;
        form.querySelector('strong').textContent = row.client_name;
        form.querySelector('small').textContent = currentUser?.crm_timezone || '';
        const days = form.querySelector('.dq-days');
        const choose = n => {
            const today = crmLocalInput(new Date());
            const date = new Date(today.slice(0,10) + 'T00:00:00Z');
            if (n === 'month') {
                const d = date.getUTCDate();
                date.setUTCMonth(date.getUTCMonth()+2,0);
                date.setUTCDate(Math.min(d,date.getUTCDate()));
            } else date.setUTCDate(date.getUTCDate()+n);
            const clock = (fields.at.value || today).slice(11,16);
            fields.at.value = date.toISOString().slice(0,10) + 'T' + clock;
            for (const b of days.children) b.setAttribute('aria-pressed', String(b.dataset.days === String(n)));
        };
        for (const [n,label] of [[1,tr('Mañana','Tomorrow')],[3,tr('3 días','3 days')],
            [7,tr('1 semana','1 week')],[14,tr('2 semanas','2 weeks')],['month',tr('1 mes','1 month')]]) {
            const b = button(label, () => choose(n));
            b.dataset.days = n;
            days.append(b);
        }
        fields.at.min = crmLocalInput(new Date());
        if (future) fields.at.value = crmLocalInput(new Date(row.next_action_at));
        fields.at.oninput = () => {for (const b of days.children) b.removeAttribute('aria-pressed');};
        const add = (value, label) => fields.mode.add(new Option(label, value));
        if (!dateOnly) {
            add('contact', tr('Hablé con el cliente','Spoke by phone'));
            if (!deal) add('missed', tr('No contestó','No answer'));
            if (early) add('interested', tr('Está interesado','Interested'));
            if (row.entity_type === 'customer') add('done',tr('Llamada completada sin próxima fecha','Completed without a follow-up'));
            if ((lead || row.activity_type === 'CALL' && !deal) && hasModule('COMMERCE')) {
                if (currentUser.role !== 'OPERATIONS_OFFICER') add('quote',tr('Solicita cotización','Requests a quote'));
                if (NuraSales.canCollect()) add('sale',tr('Compró','Purchased'));
            }
            if (deal) add('closed_won',tr('Aceptó la cotización','Accepted quote'));
            if (early || deal) add(deal ? 'closed_lost' : 'LOST',tr('No le interesa','Not interested'));
            add('other', tr('Otros resultados y canales','Other outcomes and channels'));
        }
        add('postpone', tr('Solo posponer','Postpone only'));
        const submit = form.querySelector('[type=submit]'), error = form.querySelector('[role=alert]');
        const detailed = () => ['other','quote','sale','LOST','closed_won','closed_lost'].includes(fields.mode.value);
        fields.mode.onchange = () => {
            const mode = fields.mode.value;
            const skipDate = detailed() || mode === 'done';
            days.hidden = form.querySelector('.dq-date').hidden = fields.at.disabled = skipDate;
            form.querySelector('.dq-note').hidden = ['postpone','quote','sale'].includes(mode);
            form.querySelector('.dq-postpone').hidden = mode !== 'postpone';
            submit.textContent = detailed() ? tr('Continuar','Continue') : tr('Guardar','Save');
            if (mode === 'missed' && !fields.at.value) choose(1);
            error.textContent = '';
        };
        fields.mode.onchange();
        form.querySelector('.dq-buttons button').onclick = () => sheet.close();
        form.onsubmit = e => {
            e.preventDefault();
            const mode = fields.mode.value, note = fields.memo.value.trim();
            if (detailed()) {
                // Existing editor owns permissions, commercial actions and close confirmations.
                sheet.close();
                openDailyQueueResultModal(row.entity_type,row.entity_id);
                get('dq-res-note').value = note;
                if (mode === 'quote' || mode === 'sale') {
                    get('dq-options').querySelector('[data-commercial="'+mode+'"]')?.click();
                } else if (mode !== 'other') {
                    const preset = get('dq-options').querySelector('[data-stage="'+mode+'"]');
                    if (preset) preset.click();
                    else if (lead) {
                        get('dq-res-stage').value = mode;
                        syncDailyQueueResultStageUI();
                    }
                } else if (fields.at.value) {
                    get(lead?'dq-res-next-action-at':deal?'dq-res-deal-next-at':'dq-res-cust-next-at').value = fields.at.value;
                }
                return;
            }
            const interaction_id = row.interaction_id || null;
            if (mode === 'contact' || mode === 'postpone') {
                save(row, {mode, expected_at:row.next_action_at || null, interaction_id,
                    next_action_at:fields.at.value, note:mode === 'contact' ? note : null},submit,error);
                return;
            }
            const result = {channel:'call', note:note || fields.mode.selectedOptions[0].textContent,
                interaction_id, next_action_at:mode === 'done' ? null : fields.at.value};
            if (mode === 'missed') {
                result.no_answer = true;
                if (lead && ['NEW','CONTACT_ATTEMPTED'].includes(row.stage_or_status)) result.stage = 'CONTACT_ATTEMPTED';
            } else if (mode === 'interested') result.stage = 'CONTACTED';
            save(row,result,submit,error,'result');
        };
        sheet.showModal();
    }
    function reset() {
        ++session;
        clearTimeout(noticeTimer);
        notice.hidden = true;
        notice.replaceChildren();
        if (sheet.open) sheet.close();
        sheet.replaceChildren();
        select('today');
    }
    return {labels, reset, open, canPlan, refresh, today:()=>select('today'), translate:()=>select(view)};
})();
