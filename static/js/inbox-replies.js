/* Keep manual logs and real provider submissions on separate controls. */
const InboxReplies = (() => {
    function label(state,t){
        return ({
            pending:t('En proceso','Processing'),unknown:t('Sin confirmar','Unconfirmed'),
            accepted:t('Aceptado por Meta','Accepted by Meta'),sent:t('Enviado','Sent'),
            delivered:t('Entregado','Delivered'),read:t('Leído','Read'),failed:t('Fallido','Failed')
        })[state] || t('Sin confirmar','Unconfirmed');
    }
    function mount({r,$,t,esc,date,dialog,api,reload,viewer}){
        const wa=r.whatsapp, area=$('#ib-wa-actions'), modal=$('#ib-dialog');
        if(!area || (!wa && !r.remembered && !r.messages.some(m=>m.delivery || m.source==='whatsapp_cloud')))return;
        const menu=$('#ib-wa-menu');
        const csrf=getCookie('csrf_token'), source=r.messages.find(m=>m.id===wa?.reply_to);
        const valid=()=>area.isConnected && viewer===currentUser && !document.hidden &&
            csrf===getCookie('csrf_token') && $('#ib-pane')?.dataset.thread===String(r.id);
        const action=(text,handler,id,primary=false)=>{
            const b=document.createElement('button');
            b.type='button'; b.textContent=text; b.id='ib-wa-'+id;
            if(primary)b.className='ib-primary';
            b.onclick=()=>{
                if(!valid())return;
                if(menu)menu.parentElement.open=false;
                handler();
            };
            if(id==='stop' && menu)menu.append(b);
            else area.append(b);
        };
        area.hidden=false;
        if(wa) {
            const hint=document.createElement('small');
            hint.textContent=({
                blocked:t('Baja registrada. Envíos bloqueados.','Opted out. Sending blocked.'),
                not_allowed:t('Destinatario sin autorización.','Recipient not authorized.'),
                ambiguous:t('Revisa las identidades vinculadas. Envío bloqueado.', 'Check linked identities. Sending blocked.'),
                changed:t('Revisa los mensajes recientes antes de responder.','Review recent messages before replying.'),
                expired:t('Ventana de 24 h cerrada.','24-hour window closed.'),
                attempted:t('Respuesta registrada. Revisa su estado.','Reply recorded. Check its status.'),
                closed:t('Sin respuesta pendiente.','No reply pending.')
            })[wa.reason] || (source?t('Puedes responder hasta el ','Reply until ')+date(wa.until):t('Revisa el mensaje original.','Check the original message.'));
            area.append(hint);
            if(!wa.reason && source)action(t('Responder por WhatsApp','Reply on WhatsApp'),()=>open(false),'reply',true);
            if(wa.reminders && viewer.role==='OWNER_ADMIN' && !['blocked','not_allowed','ambiguous','changed'].includes(wa.reason)){
                action(t('Recordar cita','Remind about appointment'),
                    ()=>InboxAppointments.open({r,$,t,esc,dialog,api,reload,valid,discard}),'reminder');
            }
            if(wa.reason!=='blocked')action(t('Registrar baja','Opt out'),()=>open(true),'stop');
            if(menu && !menu.childElementCount)menu.parentElement.hidden=true;
        }else{
            const hint=document.createElement('small');
            hint.textContent=t('Solo recepción · No puedes responder desde esta cuenta en este chat.',
                'Receive only · Replies are unavailable for this account in this chat.');
            area.append(hint);
        }
        if(!$('#ib-team'))action(t('Actualizar','Refresh'),reload,'sync');

        function open(stop){
            const identity=`<strong>${esc(r.person.name)}</strong> · ${esc(wa.hint)}`;
            const quote=`<div class="ib-wa-source">${identity}<p dir="auto">${esc(source?.body)}</p></div>`;
            const snapshot={reply_to:wa.reply_to,last_id:r.messages.at(-1).id,confirm:true};
            const title=t('Responder por WhatsApp','Reply on WhatsApp');
            const active=()=>valid() && modal.open && !!$('#ib-wa-compose');
            function write(text=''){
                dialog(title,`<div id="ib-wa-compose">${quote}
                    <label>${t('Respuesta al remitente original','Reply to the original sender')}
                    <textarea id="ib-wa-text" maxlength="3000" rows="4" dir="auto"></textarea></label>
                    <button type="button" id="ib-wa-preview" class="ib-primary">${t('Revisar envío','Review reply')}</button></div>`);
                const input=$('#ib-wa-text');
                input.value=text;
                input.focus();
                $('#ib-wa-preview').onclick=()=>{
                    if(!active())return;
                    if(!input.value.trim()){input.focus();return;}
                    review(input.value.trim());
                };
            }
            function review(text){
                const warning=t('Se bloquearán las respuestas y los recordatorios de NURA a este remitente en el número conectado. No se enviará ningún mensaje.',
                                'NURA replies and reminders to this sender on the connected number will be blocked. No message will be sent.');
                dialog(stop?t('Registrar baja','Opt out'):t('Confirmar envío','Confirm send'),
                    `<div id="ib-wa-compose">${identity}
                        ${stop?'<p>'+warning+'</p>':`<p dir="auto" class="ib-preview">${esc(text)}</p>
                        <button type="button" id="ib-wa-edit">${t('Editar','Edit')}</button>`}
                        <button type="button" id="ib-wa-submit" class="ib-primary">${stop?
                            t('Confirmar baja','Confirm opt-out'):t('Enviar por WhatsApp','Send via WhatsApp')}</button></div>`);
                if(!stop)$('#ib-wa-edit').onclick=()=>{if(active())write(text);};
                const form=$('#ib-wa-compose');
                $('#ib-wa-submit').onclick=async e=>{
                    if(!active() || !form.isConnected || e.currentTarget.disabled)return;
                    form.querySelectorAll('button').forEach(b=>b.disabled=true);
                    e.currentTarget.textContent=t('Procesando…','Processing…');
                    const endpoint='/whatsapp/threads/'+r.id+(stop?'/stop':'/reply');
                    try{
                        await api(endpoint,'POST',stop?snapshot:{...snapshot,body:text});
                    }catch(err){
                        if(!valid()||err.message==='stale')return;
                        const issue=$('#ib-issue');
                        issue.textContent=['409','403','404','422'].includes(err.message)?
                            t('Acción no disponible. Actualiza la conversación.','Action unavailable. Refresh the conversation.'):
                            t('Sin confirmar. Actualiza y revisa el historial antes de continuar.',
                              'Unconfirmed. Refresh and check history before continuing.');
                        if(form.isConnected && modal.open)discard();
                        area.querySelectorAll('button:not(#ib-wa-sync)').forEach(b=>b.disabled=true);
                        if($('#ib-wa-stop'))$('#ib-wa-stop').disabled=true;
                        return;
                    }
                    if(!valid())return;
                    if(form.isConnected && modal.open)discard();
                    reload();
                };
            }
            if(stop)review(); else write();
        }
    }
    // Closing or backgrounding the confirmation discards its private draft.
    function discard(){
        const form=document.getElementById('ib-wa-compose');
        if(form){
            const modal=form.closest('dialog');
            modal.close();
            modal.replaceChildren();
        }
    }
    document.addEventListener('visibilitychange',()=>{if(document.hidden)discard();});
    window.addEventListener('pagehide',discard);
    return {mount,label,discard};
})();
