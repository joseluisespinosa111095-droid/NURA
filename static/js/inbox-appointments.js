/* Separate confirmation for an approved appointment reminder. No free-text parameters. */
const InboxAppointments = (() => {
    function open({r,$,t,esc,dialog,api,reload,valid,discard}) {
        const wa=r.whatsapp, path='/whatsapp/threads/'+r.id+'/reminders';
        const snapshot={reply_to:wa.reply_to,last_id:r.messages.at(-1).id};
        const title=t('Recordatorio de cita','Appointment reminder');
        const identity=`<strong>${esc(r.person.name)}</strong> · ${esc(wa.hint)}`;
        const sources={signed:t('Documento firmado','Signed document'),
            form:t('Formulario','Form'),whatsapp:t('Mensaje de WhatsApp','WhatsApp message')};
        const modal=dialog(title,'<div id="ib-wa-compose"></div>');
        const panel=$('#ib-wa-compose');
        const active=()=>valid() && modal.open && panel.isConnected;
        const show=content=>{
            panel.innerHTML=`<div class="ib-reminder">${identity}${content}</div>`;
            $('#ib-warning').textContent='';
        };
        function problem(e,submitting=false) {
            if(!active() || e.message==='stale')return;
            const text=({
                '403':t('No tienes permiso para esta acción.','You cannot perform this action.'),
                '409':t('Revisa la cita, el remitente y su autorización. Actualiza antes de continuar.',
                        'Check the booking, sender and consent. Refresh before continuing.'),
                '422':t('Revisa la fecha y la referencia del permiso.','Check the consent date and reference.'),
                '503':t('No se pudieron verificar las plantillas de Meta.','Could not verify Meta templates.')
            })[e.message] || (submitting
                ?t('Envío sin confirmar. Actualiza y consulta el historial antes de continuar.',
                   'Send unconfirmed. Refresh and check history before continuing.')
                :t('No se pudo completar la consulta.','Unable to complete the request.'));
            $('#ib-warning').textContent=text;
        }
        async function load(){
            show(`<p role="status">${t('Revisando disponibilidad…','Checking availability…')}</p>`);
            try {
                const data=await api(path+'?'+new URLSearchParams(snapshot));
                if(!active())return;
                if(!data.consent){consent();return;}
                const grant=`<p>${t('Permiso registrado','Consent recorded')} · ${esc(sources[data.consent.source])} · ${esc(data.consent.granted_on)}</p>`;
                if(!data.appointments.length){
                    show(grant+`<p>${t('No hay citas futuras pendientes de recordatorio.',
                        'No upcoming appointments need a reminder.')}</p>`);
                }else if(!data.templates.length){
                    show(grant+`<p>${t('No hay plantillas de citas aprobadas y habilitadas.',
                        'No approved appointment templates are enabled.')}</p>`);
                }else select(data,grant);
            }catch(e){if(active()){show('');problem(e);}}
        }
        function consent(){
            show(`<p>${t('Registra el permiso que el cliente ya dio a este negocio para recibir recordatorios de citas por WhatsApp.',
                'Record existing permission for this business to send WhatsApp appointment reminders.')}</p>
                <form id="ib-consent">
                    <label>${t('Dónde se obtuvo','Consent source')}
                        <select name="source" required><option value="">${t('Elegir','Choose')}</option>
                        ${Object.entries(sources).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
                    <label>${t('Fecha del permiso','Consent date')}<input type="date" name="granted_on" required></label>
                    <label>${t('Referencia de evidencia','Evidence reference')}
                        <input name="reference" maxlength="64" required pattern="[A-Za-z][A-Za-z0-9_\\x2d]{3,63}" autocomplete="off" placeholder="REF-1234"></label>
                    <small>${t('Usa un código de 4 a 64 caracteres que empiece con letra. Omite nombres, teléfonos y notas.',
                        'Use a 4–64 character code starting with a letter. Omit names, phone numbers and notes.')}</small>
                    <label class="ib-attest"><input type="checkbox" required>
                    ${t('Verifiqué la identidad y el permiso para estos recordatorios.',
                        'I verified the recipient and permission for these reminders.')}</label>
                    <button type="submit" class="ib-primary">${t('Guardar permiso','Save consent')}</button>
                    <small>${t('Guardar no envía mensajes.','Saving does not send a message.')}</small>
                </form>`);
            const form=$('#ib-consent'), save=form.querySelector('button');
            form.onsubmit=async e=>{
                e.preventDefault();
                if(!active() || save.disabled || !form.isConnected || !form.reportValidity())return;
                save.disabled=true;
                const fields=Object.fromEntries(new FormData(form));
                try {
                    await api(path+'/consent','POST',{...snapshot,...fields,scope:'appointment_reminders',confirm:true});
                    if(active())load();
                }catch(err){problem(err);save.disabled=false;}
            };
        }
        function select(data,grant){
            show(grant+`<label>${t('Cita · horario del negocio','Appointment · business time')}
                <select id="ib-booking"></select></label>
                <label>${t('Plantilla de Meta','Meta template')}<select id="ib-approved"></select></label>
                <button class="ib-primary" id="ib-review-reminder" type="button">${t('Revisar mensaje','Review message')}</button>`);
            const booking=$('#ib-booking'), approved=$('#ib-approved');
            data.appointments.forEach((a,i)=>booking.add(new Option(a.date+' · '+a.time+' · #'+a.id,i)));
            data.templates.forEach((m,i)=>approved.add(new Option(m.name+' · '+m.language,i)));
            $('#ib-review-reminder').onclick=()=>{
                if(!active())return;
                const item=data.appointments[booking.value], template=data.templates[approved.value];
                const text=template.body.replace('{{1}}',item.date).replace('{{2}}',item.time);
                show(`<p>${esc(template.name)} · ${esc(template.language)} · #${item.id}</p>
                    <p dir="auto" class="ib-preview">${esc(text)}</p>
                    <p>${t('Confirma el destinatario y la cita. Se permite un intento por cita.',
                        'Check the recipient and booking. One attempt per appointment.')}</p>
                    <button id="ib-reselect" type="button">${t('Volver','Back')}</button>
                    <button id="ib-send-reminder" type="button" class="ib-primary">${t('Enviar por WhatsApp','Send via WhatsApp')}</button>`);
                $('#ib-reselect').onclick=()=>{if(active())select(data,grant);};
                const submit=$('#ib-send-reminder');
                submit.onclick=async()=>{
                    if(!active() || !submit.isConnected || submit.disabled)return;
                    submit.disabled=$('#ib-reselect').disabled=true;
                    submit.textContent=t('Procesando…','Processing…');
                    try {
                        await api(path,'POST',{...snapshot,confirm:true,appointment_id:item.id,
                            scheduled_at:item.scheduled_at,template_id:template.id,revision:template.revision});
                        if(!valid())return;
                        if(active())discard();
                        reload();
                    }catch(e){
                        if(active()){
                            show('');
                            problem(e,true);
                        }
                    }
                };
            };
        }
        load();
    }
    return {open};
})();
