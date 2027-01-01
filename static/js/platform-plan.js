/* Aggregate usage only. Discard snapshots and stale requests on tab, business or session change. */
window.PlatformPlan = (() => {
    const panel=document.getElementById('plat-detail-pane-plan');
    const tab=document.getElementById('plat-detail-tab-btn-plan');
    const tr=(es,en)=>NuraI18n.currentLang==='es'?es:en;
    let sequence=0;
    function reset(){
        sequence++;
        panel.replaceChildren();
    }
    function configure(detail){
        reset();
        tab.hidden=!detail || detail.slug==='platform';
        tab.textContent=tr('Plan y uso','Plan & usage');
        if(!tab.hidden && !panel.hidden)open(detail);
    }
    function action(title,handler){
        const btn=document.createElement('button');
        btn.type='button';
        btn.textContent=title;
        btn.onclick=handler;
        return btn;
    }
    async function open(detail,saved=false){
        reset();
        const id=sequence, viewer=currentUser;
        const valid=()=>id===sequence && detail===platformSelectedTenant && currentUser===viewer &&
            isPlatformSuperadmin(viewer) && !panel.hidden && detail.slug!=='platform';
        if(!valid())return;
        const url='/api/platform/tenants/'+Number(detail.id)+'/subscription';
        panel.textContent=tr('Cargando plan…','Loading plan…');
        try {
            const data=await platformFetch(url,{cache:'no-store'});
            if(!valid())return;
            if(data.tenant_id!==Number(detail.id))throw Error();
            render(data,detail,valid,url,saved);
        } catch {
            if(!valid())return;
            panel.textContent=tr('No se pudo cargar el plan. ','Unable to load plan. ');
            panel.append(action(tr('Reintentar','Retry'),()=>open(detail)));
        }
    }
    function render(d,detail,valid,url,saved){
        const s=d.settings, locale=tr('es-MX','en-US');
        const fmt=n=>Number(n).toLocaleString(locale);
        const bytes=n=>new Intl.NumberFormat(locale,{maximumFractionDigits:2}).format(n>=1048576?n/1048576:n>=1024?n/1024:n)
            +(n>=1048576?' MiB':n>=1024?' KiB':' B');
        const tile=(title,value)=>`<div><small>${title}</small><strong>${escapeHtml(String(value))}</strong></div>`;
        const options=rows=>rows.map(([key,label])=>`<option value="${key}">${label}</option>`).join('');
        const modes=options([['',tr('Heredar del servidor','Server default')],['on',tr('Permitir','Allow')],['off',tr('Desactivar','Disable')]]);
        const storage=Object.values(d.storage).reduce((a,b)=>a+b,0);
        const last=d.last_activity?new Date(d.last_activity).toLocaleString(locale,{dateStyle:'medium',timeStyle:'short',timeZone:d.timezone}):'—';
        const trial=s.status==='trial' ? (d.today>s.trial_end?tr('Prueba vencida','Trial expired'):
            d.today<s.trial_start?tr('Prueba programada','Scheduled trial'):tr('Prueba en curso','Trial in progress')):'';
        panel.innerHTML=`
            <form class="plan-form">
                <header><h3>${tr('Suscripción','Subscription')}</h3><b>${trial}</b></header>
                <div class="plan-fields">
                    <label>${tr('Paquete','Plan')}<select name="plan">${options([['',tr('Sin asignar','Unassigned')],
                        ['essential','NURA Essential'],['intelligence','NURA Intelligence'],['pro','NURA Pro']])}</select></label>
                    <label>${tr('Estado','Status')}<select name="status">${options([['unassigned',tr('Sin asignar','Unassigned')],
                        ['trial',tr('Prueba','Trial')],['active',tr('Activa','Active')],['past_due',tr('Pago pendiente','Past due')],
                        ['cancelled',tr('Cancelada','Cancelled')]])}</select></label>
                    <label>${tr('Inicio de prueba','Trial start')}<input type="date" name="trial_start"></label>
                    <label>${tr('Último día de prueba','Last trial day')}<input type="date" name="trial_end"></label>
                    <label>${tr('Límite de usuarios activos','Active user limit')}
                        <input name="seat_limit" type="number" inputmode="numeric" step="1" max="2147483647"
                            placeholder="${tr('Sin límite','Unlimited')}"></label>
                    <div class="plan-seats">${tr('Usuarios activos','Active users')}<strong>${fmt(d.active_users)}</strong></div>
                </div>
                <p>${tr('El paquete, el estado y las fechas son de control interno. No generan cobros, cambios de módulos ni suspensiones automáticas.',
                    'Plan, status and dates are for tracking. They do not trigger charges, module changes or automatic suspension.')}</p>
                <header><h3>${tr('Acceso por negocio','Business access')}</h3><button type="button" id="plan-modules">${tr('Editar módulos','Edit modules')} →</button></header>
                <p id="plan-codes"></p>
                <div class="plan-fields">
                    <label>NURA Intelligence<select name="intelligence">${modes}</select>
                    <small>${d.intelligence_enabled?tr('Disponible para propietarios','Available to owners'):
                        tr('Inactivo · requiere Comercio y autorización','Off · requires Commerce and authorization')}</small></label>
                    <label>WhatsApp<select name="whatsapp">${modes}</select>
                    <small>${!d.whatsapp_allowed?tr('Pausado','Paused'):d.whatsapp_bound?
                        tr('Línea configurada · sujeto a permisos','Line configured · permissions apply'):tr('Sin línea configurada','No line configured')}</small></label>
                </div>
                <p>${tr('Desactivar WhatsApp detiene la entrada y el envío de mensajes nuevos. Al permitirlo se mantienen las restricciones de Meta y del piloto.',
                        'Disabling WhatsApp stops new incoming and outgoing messages. Allowing it preserves Meta and pilot restrictions.')}</p>
                <div role="status" aria-live="polite"></div>
                <footer><button type="button" id="plan-reload">${tr('Actualizar','Refresh')}</button>
                    <button type="submit">${tr('Guardar cambios','Save changes')}</button></footer>
            </form>
            <header><h3>${tr('Uso del negocio','Business usage')}</h3></header>
            <div class="plan-metrics">
                ${tile(tr('Configuración completada','Setup completed'),fmt(d.adoption)+'%')}
                ${tile(tr('Usuarios con actividad · 7 días','Active team · 7 days'),fmt(d.users_7d))}
                ${tile(tr('Análisis de IA · hoy','AI analysis · today'),fmt(d.advice_used)+' / '+fmt(d.advice_limit))}
                ${tile(tr('Archivos almacenados','Stored files'),bytes(storage))}
            </div>
            <p id="plan-last"></p>
            <details><summary>${tr('Cómo se mide el uso','How usage is measured')}</summary>
                <p>${tr('IA cuenta las reservas de análisis comercial de hoy, incluidos intentos fallidos. El espacio suma archivos guardados y excluye registros y respaldos.',
                'AI counts commercial analysis reservations today including failed attempts. Storage covers stored files and excludes records and backups.')}</p>
                <div class="plan-metrics">${[['documents',tr('Documentos','Documents')],['catalog',tr('Catálogo','Catalog')],
                    ['properties',tr('Inmuebles','Properties')],['whatsapp','WhatsApp']].map(([k,label])=>tile(label,bytes(d.storage[k]))).join('')}</div>
            </details>`;
        panel.querySelector('#plan-last').textContent=tr('Última actividad · ','Last activity · ')+last+' · '+d.timezone;
        panel.querySelector('#plan-codes').textContent=d.modules.join(' · ');
        const form=panel.querySelector('form'), fields=form.elements, notice=panel.querySelector('[role=status]');
        const save=form.querySelector('[type=submit]');
        for(const k of ['plan','status','trial_start','trial_end','seat_limit']) fields[k].value=s[k]??'';
        for(const k of ['intelligence','whatsapp']) fields[k].value=s[k]==null?'':s[k]?'on':'off';
        fields.seat_limit.min=Math.max(1,d.active_users);
        function dates(){
            fields.trial_start.required=fields.status.value==='trial'||!!fields.trial_end.value;
            fields.trial_end.required=fields.status.value==='trial'||!!fields.trial_start.value;
            fields.trial_end.min=fields.trial_start.value;
        }
        dates();
        form.oninput=dates;
        notice.textContent=saved?tr('Cambios guardados.','Changes saved.'):'';
        panel.querySelector('#plan-reload').onclick=()=>{if(valid())open(detail);};
        panel.querySelector('#plan-modules').onclick=()=>{
            if(!valid())return;
            switchPlatformDetailTab('overview');
            document.getElementById('plat-detail-modules-list').scrollIntoView({block:'center'});
        };
        form.onsubmit=async event=>{
            event.preventDefault();
            if(!valid()||save.disabled||!form.reportValidity())return;
            const body={revision:s.revision};
            for(const k of ['plan','status','trial_start','trial_end']) body[k]=fields[k].value||null;
            body.seat_limit=fields.seat_limit.value?Number(fields.seat_limit.value):null;
            for(const k of ['intelligence','whatsapp']) body[k]=fields[k].value?fields[k].value==='on':null;
            if(body.whatsapp===false && s.whatsapp!==false &&
                !window.confirm(tr('¿Pausar mensajes nuevos de WhatsApp para ','Pause new WhatsApp messages for ')+detail.name+'?'))return;
            for(const el of fields)el.disabled=true;
            notice.textContent=tr('Guardando…','Saving…');
            try{
                await platformFetch(url,{method:'PATCH',body});
                if(valid())await open(detail,true);
            }catch(error){
                if(!valid())return;
                for(const el of fields)el.disabled=false;
                notice.textContent=error.status===409?tr('Revisa el cupo o actualiza el plan antes de guardar.',
                    'Check the user limit or refresh the plan before saving.'):tr('No se pudo guardar. Revisa los datos.','Unable to save. Check your entries.');
            }
        };
    }
    return {reset,configure,open};
})();
