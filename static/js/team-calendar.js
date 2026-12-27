/* Opt-in team booking for CORE. All times below are local wall minutes. */
window.TeamAgenda = (() => {
    'use strict';
    const tr = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const esc = value => escapeHtml(String(value ?? ''));
    const pad = n => String(n).padStart(2,'0');
    const hm = t => pad(Math.floor(t/60))+':'+pad(t%60);
    const minutes = s => +s.slice(0,2)*60 + +s.slice(3,5);
    const time = (t, suffix=true) => (Math.floor(t/60)%12||12)+':'+pad(t%60)+
        (!suffix?'':t%1440<720?' AM':' PM');
    const range = (a,b) => Array.from({length:Math.max(0,(b-a)/15)},(_,i)=>a+i*15);
    const weekday = day => (new Date(day+'T12:00:00Z').getUTCDay()+6)%7;
    const starts = row => !row?.open ? [] : range(row.start,row.end)
        .filter(t=>row.pause_start==null || t<row.pause_start || t>=row.pause_end);
    const workLabel = r => !r?.open ? tr('Cerrado','Closed') :
        time(r.start)+' – '+time(r.end)+(r.pause_start==null?'':' · '+tr('Pausa ','Break ')+time(r.pause_start)+' – '+time(r.pause_end));
    const owner = () => currentUser?.role === 'OWNER_ADMIN';
    const hue = i => ['teal','violet','blue','rose'][Math.max(0,i)%4];
    const api = '/api/leads/calendar/';
    async function read(path) {
        const res = await fetch(api+path, {cache:'no-store'});
        if (!res.ok) throw Error(tr('No se pudo cargar la agenda.','Unable to load the calendar.'));
        return res.json();
    }

    // Half-open intervals let an appointment end exactly at the next booking.
    function availability(row, blocks, user, start, duration, now) {
        if (start === null || !row?.open || start < row.start || start >= row.end)
            return {free:0, reason:'hours'};
        if (start <= now) return {free:0, reason:'past'};
        let limit = row.end, reason = 'hours';
        if (row.pause_start != null && start < row.pause_end) {
            limit = row.pause_start;
            reason = 'pause';
        }
        for (const b of blocks) {
            if (b.end <= start || b.start >= limit || (b.provider && b.provider !== user && !b.client)) continue;
            limit = b.start;
            reason = b.clock_change?'dst':b.client?'client':b.provider?'provider':'unassigned';
        }
        const free = 15*Math.max(0,Math.floor((limit-start)/15));
        return {ok:free>=duration, free, reason, limit};
    }

    function picker({input,submit,day,contact,previous,slot}) {
        const viewer = currentUser;
        const source = input.parentElement;
        const root = document.createElement('section');
        root.className = 'ag ag-picker';
        if (previous) source.after(root);
        else source.parentElement.after(root);
        let uid = slot?.uid ?? previous?.assigned_user_id ?? null;
        let dur = previous?.duration_minutes || 30, service = previous?.service_name || '';
        let start = slot?.start ?? null, afternoon = (start??0)>=720;
        let data, seq=0, closed=false, ready, error=false, initial=true;
        let services=null;
        const suggestions=previous?'ag-move-services':'ag-create-services';
        function showServices() {
            const list = root.querySelector('datalist');
            if (list) list.innerHTML=(services || []).map(name=>'<option value="'+esc(name)+'"></option>').join('');
        }
        async function loadServices() {
            services=[];
            if (!hasModule('COMMERCE')) return;
            try {
                const res=await fetch('/api/commerce/items?item_type=service&limit=100');
                if (!active() || !res.ok) return;
                const catalog=await res.json();
                if (!active()) return;
                services=(catalog.items || []).map(s=>s.name).filter(name=>name && name.length<=80);
                showServices();
            } catch { /* The service name can always be entered by hand. */ }
        }
        const active = () => !closed && viewer===currentUser;
        const dayRow = () => data?.week?.[weekday(day)];
        const now = () => {
            const wall = crmLocalInput();
            return day < wall.slice(0,10) ? 1440 : day > wall.slice(0,10) ? -1 : minutes(wall.slice(11));
        };
        const check = (id,t,cutoff) => availability(dayRow(),data.blocks,id,t,dur,cutoff);
        function choices(cutoff) {
            const all = [];
            for (const t of starts(dayRow())) {
                for (const p of data.providers) {
                    if (check(p.id,t,cutoff).ok) all.push({p,t});
                }
            }
            return all;
        }
        function select(id,t) {
            uid=id; start=t; afternoon=t>=720;
        }
        async function refresh() {
            const key=++seq;
            error=false;
            const person=contact();
            const query=new URLSearchParams({day});
            if (person?.id) query.set(person.contact_type+'_id',person.id);
            if (previous?.interaction_id) query.set('ignore_id',previous.interaction_id);
            else if (previous?.contact_type==='lead') query.set('moving_reminder','true');
            root.setAttribute('aria-busy','true');
            if (data?.revision) submit.disabled=true;
            try {
                const result=await read('slots?'+query);
                if (!active() || key!==seq) return;
                data=result;
                if (!data.revision) {
                    root.replaceChildren();
                    source.hidden=input.disabled=submit.disabled=false;
                    return;
                }
                source.hidden=input.disabled=true;
                if (uid===null) uid=data.providers.find(x=>x.id===viewer.id)?.id ?? data.providers[0]?.id;
                if (initial && start===null && !previous) {
                    const options=choices(now()), first=options.find(x=>x.p.id===uid) || options[0];
                    if (first) select(first.p.id,first.t);
                }
                initial=false;
                paint();
                if (services===null) loadServices();
            } catch {
                if (!active() || key!==seq) return;
                error=submit.disabled=true;
                root.innerHTML='<p role="alert">'+tr('No se pudo comprobar la disponibilidad.','Unable to check availability.')+
                    '</p><button type="button" data-refresh>'+tr('Reintentar','Retry')+'</button>';
            } finally {
                if (active() && key===seq) root.removeAttribute('aria-busy');
            }
        }
        function reload() { ready=refresh(); return ready; }
        function paint() {
            const r=dayRow(), cutoff=now(), slots=starts(r);
            if (!slots.some(t=>(t>=720)===afternoon)) afternoon=!afternoon;
            const list=data.providers;
            const who=list.find(p=>p.id===uid);
            const state=who && check(uid,start,cutoff);
            const good=!!state?.ok;
            submit.disabled=!good;
            input.value=good ? day+'T'+hm(start) : '';
            const short=n=>tr('Solo ','Only ')+n+' min';
            const msg=(s,p)=>({
                past:tr('Ese horario ya pasó.','This time has passed.'),
                hours:tr('La cita debe caber en el horario del negocio.','The visit must fit within business hours.'),
                pause:tr('La cita se cruza con la pausa.','This overlaps a break.'),
                client:tr('El cliente tiene otra cita.','This client has another appointment.'),
                dst:tr('Hay un cambio de hora.','The clocks change during this time.'),
                unassigned:tr('Hay una cita anterior sin asignar.','An existing visit needs assignment.'),
                provider:esc(p.name)+tr(' tiene otra cita',' has another visit')+
                    (s.limit>start?tr(' a las ',' at ')+time(s.limit):'')+'.',
            })[s.reason];
            const providers=list.map((p,i)=>{
                const s=check(p.id,start,cutoff);
                const label=start==null?tr('Ver horarios','View times'):s.ok?tr('Disponible','Available'):
                    s.free?short(s.free):s.reason==='provider'?tr('Ocupado','Busy'):tr('Sin espacio','Unavailable');
                return `<button type="button" data-person="${p.id}" aria-pressed="${p.id===uid}" class="ag-person ${hue(i)}">
                    <i>${esc(p.name.replace(/^Dra?\.\s*/i,'').slice(0,1))}</i>
                    <span>${esc(p.name)}<small class="${start!=null&&!s.ok?'ag-bad':''}">${label}</small></span></button>`;
            }).join('');
            const times=who?slots.filter(t=>(t>=720)===afternoon).map(t=>{
                const s=check(uid,t,cutoff);
                const style=s.ok?'free':s.free?'short':'busy';
                return `<button type="button" data-time="${t}" class="${style}" aria-pressed="${t===start}"
                    aria-label="${time(t)}${s.ok?'':s.free?', '+short(s.free):tr(', no disponible',', unavailable')}">
                    ${time(t,false)}${style==='short'?'<small>'+short(s.free)+'</small>':''}</button>`;
            }).join(''):'';
            let note='';
            if (!list.length) note=tr('El administrador debe habilitar a alguien para atender.','An admin must enable a provider.');
            else if (!who) note=tr('Elige quién atenderá la cita.','Select an available provider.');
            else if (!r?.open) note=tr('Día cerrado. Elige otra fecha.','Closed. Choose another date.');
            else if (start===null) note=tr('Elige la hora de inicio.','Choose a start time.');
            else if (good) {
                note=`<b class="ag-summary"><span>${esc(who.name)}</span>${time(start)} – ${time(start+dur)}</b>`;
                if (data.blocks.some(b=>b.provider===uid && b.start===start+dur))
                    note+='<small>'+tr('La siguiente cita empieza a las ','The next visit starts at ')+time(start+dur)+'.</small>';
            } else {
                const options=choices(cutoff).sort((a,b)=>(a.t<start)-(b.t<start)||Math.abs(a.t-start)-Math.abs(b.t-start));
                const unique=options.filter((a,i)=>i===options.findIndex(b=>b.p.id===a.p.id)).slice(0,3);
                note=(state.free?'<b>'+short(state.free)+tr(' libres a las ',' available at ')+time(start)+'.</b> ':'')+
                    msg(state,who)+' '+(unique.length?tr('Opciones de ','Options for ')+dur+' min':tr('Prueba otra fecha.','Try another date.'))+
                    '<div class="ag-alt">'+unique.map(({p,t})=>`<button type="button" data-alt="${p.id}" data-time="${t}">${esc(p.name)} · ${time(t)}</button>`).join('')+'</div>';
            }
            const opts=range(15,135).map(n=>`<option value="${n}" ${dur===n?'selected':''}>${n} min</option>`).join('');
            root.innerHTML=`
                <div class="ag-fields">
                    <label>${tr('Servicio','Service')}<input data-service list="${suggestions}" maxlength="80" placeholder="${tr('Ej. Consulta','E.g. Consultation')}" value="${esc(service)}"><datalist id="${suggestions}"></datalist></label>
                    <label>${tr('Duración','Duration')}<select data-duration>${opts}</select></label>
                </div>
                <div class="ag-between"><b>${tr('¿Quién atiende?','Who will attend?')}</b>
                    <button type="button" data-first>${tr('Primera disponible','First available')}</button></div>
                <div class="ag-people">${providers}</div>
                <label>${tr('Fecha','Date')}<input data-date type="date" min="${crmLocalInput().slice(0,10)}" max="2100-12-31" value="${day}"></label>
                <small>${workLabel(r)} · ${esc(data.timezone)}</small>
                ${!who||!slots.length?'':`<div class="ag-between"><b>${tr('Hora de inicio','Start time')}</b>
                    <div class="ag-toggle">${[tr('Mañana','AM'),tr('Tarde','PM')].map((name,i)=>`<button type="button" data-part="${i}" aria-pressed="${!!i===afternoon}"
                    ${slots.some(t=>(t>=720)===!!i)?'':'disabled'}>${name}</button>`).join('')}</div></div>
                    <div class="ag-slots">${times}</div>`}
                <div role="status" class="ag-note ${good?'ok':''}">${note}</div>`;
            showServices();
        }
        root.oninput=e=>{if(e.target.matches('[data-service]')) service=e.target.value;};
        root.onchange=e=>{
            const el=e.target;
            if (el.matches('[data-duration]')) {dur=+el.value; paint();}
            if (el.matches('[data-date]')) {
                if (!el.value || !el.checkValidity()) {el.value=day; return;}
                day=el.value; reload();
            }
        };
        root.onclick=e=>{
            const b=e.target.closest('button');
            if (!b || root.getAttribute('aria-busy')==='true') return;
            const d=b.dataset;
            if ('refresh' in d) return reload();
            if ('time' in d) select(+d.alt || uid,+d.time);
            if ('person' in d) uid=+d.person;
            if ('part' in d) afternoon=!!+d.part;
            if ('first' in d) {
                const first=choices(now())[0];
                if (first) select(first.p.id,first.t);
                else {root.querySelector('.ag-note').textContent=tr('Sin espacio para esa duración. Prueba otra fecha.','No space left for this duration. Try another date.');return;}
            }
            paint();
            if ('time' in d || 'first' in d) root.querySelector('.ag-note').scrollIntoView({block:'nearest'});
        };
        reload();
        return {
            reload,
            close() {
                closed=true; seq++;
                root.remove();
                source.hidden=input.disabled=submit.disabled=false;
            },
            async value() {
                const current=ready;
                await current;
                if (!active() || error || current!==ready) return null;
                if (!data?.revision) return {};
                if (!data.providers.some(p=>p.id===uid) || !check(uid,start,now()).ok) {
                    paint();
                    return null;
                }
                input.value=day+'T'+hm(start);
                return {assigned_user_id:uid, duration_minutes:dur, service_name:service.trim()};
            }
        };
    }

    async function settings() {
        if (!owner()) return;
        const viewer=currentUser;
        const box=document.createElement('dialog');
        box.className='ag ag-settings';
        box.setAttribute('aria-label',tr('Horario y equipo','Hours and team'));
        document.body.append(box);
        box.onclose=()=>box.remove();
        box.innerHTML='<p>'+tr('Cargando horario…','Loading hours…')+'</p>';
        box.showModal();
        let config;
        try {config=await read('settings');}
        catch {
            box.close();
            return NuraUI.toast(tr('No se pudo cargar el horario.','Could not load hours.'),{type:'error'});
        }
        if (!box.open || viewer!==currentUser) return box.close();
        const days=tr(['Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo'],
                      ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday']);
        const week=config.revision?config.week:days.map((_,i)=>({open:i!==6,start:540,end:i===5?840:1080}));
        const hours=(label,key,value,closing=false)=>`<label>${label}<select data-key="${key}">${range(closing?15:0,closing?1455:1440)
            .map(n=>`<option value="${n}" ${value===n?'selected':''}>${n===1440?'24:00':time(n)}</option>`).join('')}</select></label>`;
        function drawDay(i) {
            const r=week[i];
            return `<section data-index="${i}">
                <div class="ag-between"><label class="ag-check"><input type="checkbox" data-open ${r.open?'checked':''}>${days[i]}</label>
                <button type="button" data-pause ${r.open?'':'disabled'}>${!r.open?tr('Cerrado','Closed'):r.pause_start!=null?tr('Quitar pausa','Remove break'):tr('+ Pausa','+ Break')}</button></div>
                ${r.open?`<div class="ag-fields">${hours(tr('Abre','Opens'),'start',r.start)}${hours(tr('Cierra','Closes'),'end',r.end,true)}</div>
                ${r.pause_start!=null?`<div class="ag-fields">${hours(tr('Pausa','Break'),'pause_start',r.pause_start)}${hours(tr('Regreso','Return'),'pause_end',r.pause_end,true)}</div>`:''}`:''}
            </section>`;
        }
        box.innerHTML=`<form>
            <header class="ag-between"><h2>${tr('Horario y equipo','Hours and team')}</h2><button type="button" data-close aria-label="${tr('Cerrar','Close')}">✕</button></header>
            <div class="ag-scroll">
                <h3>${tr('¿Quién atiende citas?','Who takes appointments?')}</h3>
                <p>${tr('Selecciona a quienes aparecerán en la agenda. Esto conserva sus permisos actuales.','Select who appears on the calendar. Their access stays the same.')}</p>
                ${config.users.map(u=>`<label class="ag-check"><input type="checkbox" name="provider" value="${u.id}"
                    ${(config.revision?config.providers.some(p=>p.id===u.id):u.id===viewer.id)?'checked':''}>${esc(u.name)}</label>`).join('')}
                <button type="button" data-team>${tr('Gestionar equipo y accesos','Manage team and access')} ↗</button>
                <h3>${tr('Horario del negocio','Business hours')}</h3>
                <p>${esc(config.timezone)} · ${tr('Bloques de 15 minutos','15-minute intervals')}</p>
                ${week.map((_,i)=>drawDay(i)).join('')}
            </div>
            <footer><p role="alert"></p><button type="submit" class="ag-primary">${tr('Guardar horario y equipo','Save hours and team')}</button></footer>
        </form>`;
        let acknowledge=false;
        const form=box.querySelector('form'), message=box.querySelector('[role=alert]'), save=form.querySelector('[type=submit]');
        const reset=()=>{acknowledge=false;message.textContent='';save.textContent=tr('Guardar horario y equipo','Save hours and team');};
        form.onchange=e=>{
            reset();
            const row=e.target.closest('[data-index]');
            if (!row) return;
            const i=+row.dataset.index;
            if (e.target.hasAttribute('data-open')) {week[i].open=e.target.checked;row.outerHTML=drawDay(i);}
            else week[i][e.target.dataset.key]=+e.target.value;
        };
        form.onclick=e=>{
            const b=e.target.closest('button');
            if (!b) return;
            if ('close' in b.dataset) box.close();
            if ('team' in b.dataset) {box.close();openTeamModal();}
            if ('pause' in b.dataset) {
                reset();
                const row=b.closest('section'), i=+row.dataset.index, r=week[i];
                if (r.pause_start!=null) r.pause_start=r.pause_end=null;
                else {
                    const middle=r.start+Math.floor((r.end-r.start)/30)*15;
                    if (r.end-r.start<45) {message.textContent=tr('Amplía el horario para añadir una pausa.','Extend the hours to add a break.');return;}
                    r.pause_start=middle; r.pause_end=Math.min(middle+60,r.end-15);
                }
                row.outerHTML=drawDay(i);
            }
        };
        form.onsubmit=async e=>{
            e.preventDefault();
            if (save.disabled || viewer!==currentUser) return;
            const provider_ids=Array.from(form.querySelectorAll('[name=provider]:checked'),el=>+el.value);
            if (!provider_ids.length) {message.textContent=tr('Elige al menos un integrante.','Choose at least one team member.');return;}
            const bad=week.findIndex(r=>r.start>=r.end || (r.pause_start!=null &&
                !(r.start<r.pause_start && r.pause_start<r.pause_end && r.pause_end<r.end)));
            if (bad>=0) {
                message.textContent=tr('Revisa el horario de ','Check hours for ')+days[bad]+'.';
                form.querySelectorAll('section')[bad].scrollIntoView({block:'nearest'});return;
            }
            save.disabled=form.inert=true;
            try {
                const res=await fetch(api+'settings',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
                    body:JSON.stringify({week,revision:config.revision,provider_ids,acknowledge})});
                const data=await res.json();
                if (viewer!==currentUser) return box.close();
                if (res.status===409 && data.detail?.code==='REVIEW_BOOKINGS') {
                    acknowledge=true;
                    message.textContent=data.detail.count+tr(' cita(s) por revisar. Las anteriores sin asignar reservan 30 min para todo el equipo. Ninguna se moverá.',
                        ' visit(s) to review. Unassigned visits reserve 30 minutes for everyone. No bookings will move.');
                    save.textContent=tr('Conservar citas y guardar','Keep appointments and save');
                    return;
                }
                if (!res.ok) throw Error(typeof data.detail==='string'?data.detail:tr('Revisa el horario.','Check your hours.'));
                box.close();
                NuraUI.toast(tr('Horario y equipo guardados','Hours and team saved'),{type:'success'});
                await loadCrmCalendar();
            } catch (err) {message.textContent=err.message;}
            finally {save.disabled=form.inert=false;}
        };
    }

    function board(root,state,register,render,load) {
        const config=state.booking, people=config.providers;
        const date=state.day, row=config.week[weekday(date)], today=crmLocalInput().slice(0,10);
        const dayEvents=state.events.filter(e=>e.date===date);
        const pending=dayEvents.filter(e=>!e.outcome && e.activity_type==='MEETING');
        const other=dayEvents.filter(e=>!pending.includes(e));
        const work=starts(row), now=crmLocalInput();
        const cards=[], extra=[];
        const dayLabel=new Date(date+'T12:00:00Z').toLocaleDateString(tr('es-MX','en-US'),
            {weekday:'long',day:'numeric',month:'long',timeZone:'UTC'});
        function tag(e) {
            return [e.provider_name,e.service_name,e.duration_minutes&&e.duration_minutes+' min'].filter(Boolean).join(' · ');
        }
        function item(e,more) {
            const ix=cards.push(e)-1;
            const label=e.outcome?Directory.outcomeLabel(e.outcome):e.activity_type==='CALL'?tr('Llamada','Call'):
                !e.assigned_user_id?tr('Sin asignar','Unassigned'):tr('Revisar','Review');
            return `<button type="button" class="ag-visit" data-visit="${ix}" ${e.outcome?'data-cal-history':'data-cal-registrar-btn'}>
                <strong>${esc(e.person_name)}</strong><span>${time(minutes(e.time))}${e.duration_minutes?' – '+time(minutes(e.time)+e.duration_minutes):''}</span>
                <small>${esc(more?[label,tag(e)].filter(Boolean).join(' · '):e.service_name||e.provider_name)}</small></button>`;
        }
        function availableColumn(e) {
            const t=minutes(e.time);
            return people.some(p=>p.id===e.assigned_user_id) && work.includes(t) && work.includes(t+e.duration_minutes-15)
                && !(row.pause_start!=null && t<row.pause_start && t+e.duration_minutes>row.pause_start);
        }
        const visible=pending.filter(availableColumn);
        for (const e of pending) if (!visible.includes(e)) extra.push(e);
        const display=work.length?range(row.start,row.end):[];
        const columns=people.map((p,i)=>{
            const events=visible.filter(e=>e.assigned_user_id===p.id);
            const cells=display.map(t=>{
                const event=events.find(e=>minutes(e.time)===t);
                if (event) return `<div style="grid-row:span ${event.duration_minutes/15}">${item(event,false)}</div>`;
                if (events.some(e=>minutes(e.time)<t&&t<minutes(e.time)+e.duration_minutes)) return '';
                const unavailable=extra.some(e=>(!e.assigned_user_id || e.assigned_user_id===p.id) &&
                    minutes(e.time)<t+15 && t<minutes(e.time)+(e.duration_minutes||30));
                if (!work.includes(t) || unavailable) return '<span class="ag-block"></span>';
                if (date+'T'+hm(t)<=now) return '<span></span>';
                return `<button type="button" class="ag-space" data-uid="${p.id}" data-at="${t}" aria-label="${tr('Agendar con ','Book with ')}${esc(p.name)} · ${time(t)}">+</button>`;
            }).join('');
            return `<div class="ag-col ${hue(i)}"><b>${esc(p.name)}</b>${cells}</div>`;
        }).join('');
        const summary=extra.length?`<h4>${tr('Por revisar','Needs review')}</h4><p>${tr('Asigna las citas anteriores desde Reprogramar.','Assign earlier visits using Reschedule.')}</p>
            <div class="ag-others">${extra.map(e=>item(e,true)).join('')}</div>`:'';
        root.innerHTML=`<section class="ag ag-board">
            <div class="ag-between"><div class="ag-actions"><button type="button" data-month>${tr('Ver mes','Month view')}</button>
            ${owner()?'<button type="button" data-settings>'+tr('Horario y equipo','Hours and team')+'</button>':''}</div>
            <button type="button" class="ag-primary" data-new>+ ${tr('Agendar','Book')}</button></div>
            <div class="ag-between ag-date"><button type="button" data-shift="-1" aria-label="${tr('Anterior','Previous')}">‹</button>
            <label>${esc(dayLabel)}<input type="date" aria-label="${tr('Fecha','Date')}" value="${date}" min="2020-01-01" max="2100-12-31"></label>
            <button type="button" data-shift="1" aria-label="${tr('Siguiente','Next')}">›</button></div>
            <div class="ag-between"><small>${workLabel(row)}</small><button type="button" data-today>${tr('Hoy','Today')}</button></div>
            ${summary}
            ${state.loading?'<p role="status">'+tr('Actualizando…','Loading…')+'</p>':
                !people.length?'<p>'+tr('Configura a quién se le pueden agendar citas.','Choose who can receive appointments.')+'</p>':
                display.length?`<div class="ag-scrollboard">
                    <div class="ag-col ag-axis"><b>15 min</b>${display.map(t=>`<span>${t%30===0?time(t,false)+(t%60===0?(t<720?' AM':' PM'):''):''}</span>`).join('')}</div>
                    ${columns}</div>`:''}
            ${other.length?'<h4>'+tr('Llamadas e historial','Calls and history')+'</h4><div class="ag-others">'+other.map(e=>item(e,true)).join('')+'</div>':''}
        </section>`;
        function go(value) {
            if (!value || value<'2020-01-01' || value>'2100-12-31') return;
            state.day=value;
            state.year=+value.slice(0,4);state.month=+value.slice(5,7);
            load();
        }
        const board=root.querySelector('.ag-board');
        board.onchange=e=>go(e.target.value);
        board.onclick=e=>{
            const b=e.target.closest('button');
            if (!b) return;
            const d=b.dataset;
            if ('month' in d) {state.showMonth=true;render();}
            if ('settings' in d) settings();
            if ('today' in d) go(today);
            if ('shift' in d) {
                const dt=new Date(date+'T12:00:00Z');
                dt.setUTCDate(dt.getUTCDate()+Number(d.shift));go(dt.toISOString().slice(0,10));
            }
            if ('new' in d) openCalendarScheduleModal(date);
            if ('at' in d) openCalendarScheduleModal(date,'lead',null,null,{uid:+d.uid,start:+d.at});
            if ('visit' in d) {
                const ev=cards[+d.visit];
                if (ev.outcome) return openCalendarEventTarget(ev.contact_type.toUpperCase(),ev.lead_id||ev.customer_id);
                openCalendarDispositionModal(register(ev),extra.includes(ev)?'rescheduled':'attended');
            }
        };
    }
    return {settings, picker, board, availability};
})();
