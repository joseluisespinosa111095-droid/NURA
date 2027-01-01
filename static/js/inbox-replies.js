/* Keep manual logs and real provider submissions on separate controls. */
const InboxReplies = (() => {
    function rejection(code,t){
        if(!Number.isInteger(code)||code<1||code>2147483647)return '';
        const detail=({
            10:t('Revisa los permisos de la aplicación.','Check app permissions.'),
            100:t('Meta rechazó un parámetro del mensaje.','Meta rejected a message parameter.'),
            190:t('Revisa la credencial de WhatsApp.','Check the WhatsApp credential.'),
            200:t('Revisa los permisos de WhatsApp.','Check WhatsApp permissions.'),
            130429:t('Se alcanzó el límite de envíos.','Sending limit reached.'),
            131005:t('Revisa el acceso de la aplicación a la línea.','Check app access to the phone number.'),
            131008:t('Falta un dato obligatorio del mensaje.','A required message field is missing.'),
            131009:t('Meta rechazó un valor del mensaje.','Meta rejected a message value.'),
            131026:t('WhatsApp no pudo entregar el mensaje.','WhatsApp could not deliver the message.'),
            131030:t('Revisa el destinatario autorizado en Meta.','Check the allowed recipient in Meta.'),
            131031:t('Revisa el estado de la cuenta en Meta.','Check the account status in Meta.'),
            131047:t('Ventana de 24 h cerrada. Espera un nuevo mensaje.','24-hour window closed. Wait for a new message.'),
            131051:t('WhatsApp no admite este tipo de mensaje.','Unsupported WhatsApp message type.'),
            131053:t('Meta no pudo procesar el archivo.','Meta could not process this file.'),
            131056:t('Demasiados mensajes seguidos a este número.','Too many messages to this number.')
        })[code]||t('Meta rechazó la solicitud.','Meta rejected the request.');
        return 'Meta '+code+' · '+detail;
    }
    function label(state,t,code){
        const reason=state==='failed'&&rejection(code,t);
        if(reason)return t('Fallido','Failed')+' · '+reason;
        return ({
            pending:t('En proceso','Processing'),unknown:t('Sin confirmar','Unconfirmed'),
            accepted:t('Aceptado por Meta','Accepted by Meta'),sent:t('Enviado','Sent'),
            delivered:t('Entregado','Delivered'),read:t('Leído','Read'),failed:t('Fallido','Failed')
        })[state] || t('Sin confirmar','Unconfirmed');
    }
    function fitKeyboard(input,frame,log){
        const vp=window.visualViewport;
        if(!vp||!frame)return;
        function fit(){
            if(!input.isConnected){reset();return;}
            const follow=log.scrollHeight-log.scrollTop-log.clientHeight<64;
            frame.style.setProperty('--ib-visible',Math.round(vp.height)+'px');
            frame.style.setProperty('--ib-top',Math.round(vp.offsetTop)+'px');
            frame.classList.toggle('ib-keyboard',vp.height<window.innerHeight-100);
            if(follow)log.scrollTop=log.scrollHeight;
        }
        function reset(){
            vp.removeEventListener('resize',fit);
            vp.removeEventListener('scroll',fit);
            frame.style.removeProperty('--ib-top');
            frame.style.removeProperty('--ib-visible');
            frame.classList.remove('ib-keyboard');
        }
        input.addEventListener('focus',()=>{fit();vp.addEventListener('resize',fit);vp.addEventListener('scroll',fit);});
        input.addEventListener('blur',reset);
    }
    // Only the server can grant this composer. Its drafts never use the manual log.
    function mountChat({r,$,t,api,area,drafts,valid,reload,syncChat,dialog,esc}){
        const scope=['wa',r.id,r.person.kind,r.person.id,r.whatsapp.hint].join('/');
        const hint=r.whatsapp.hint;
        const wrap=document.createElement('div');
        wrap.className='ib-wa-chat';
        wrap.innerHTML=`<textarea rows="1" maxlength="3000" dir="auto" id="ib-wa-text"
            autocomplete="off" enterkeyhint="enter"></textarea>
            <button type="button" class="ib-primary" id="ib-wa-send" disabled>
            <svg aria-hidden="true" viewBox="0 0 24 24" width="23" height="23" fill="currentColor">
                <path d="M3.3 3.4a.9.9 0 0 0-1.2 1l1.5 6.2 10 1.4-10 1.4-1.5 6.2a.9.9 0 0 0 1.2 1l18-7.8a.9.9 0 0 0 0-1.6z"/>
            </svg></button>`;
        const input=wrap.querySelector('textarea'),send=wrap.querySelector('button');
        const log=$('.ib-log'), notice=document.createElement('small');
        notice.setAttribute('role','status');
        notice.hidden=true;
        area.append(wrap,notice);
        const selected=InboxConversation.composer({r,area,log,input,valid,api,dialog,esc,t,report,
            ready:()=>!busy&&!stale,update:()=>schedule(50)});
        input.placeholder=t('Escribe un mensaje…','Write a message…');
        input.setAttribute('aria-label',t('Mensaje de WhatsApp para ','WhatsApp message to ')+hint);
        send.title=t('Enviar por WhatsApp a ','Send via WhatsApp to ')+hint;
        send.setAttribute('aria-label',send.title);
        let busy=false,stale=false,timer,sequence=0;
        function report(text){
            notice.hidden=!text;
            notice.textContent=text;
        }
        function resize(){
            input.style.height='auto';
            input.style.height=Math.min(112,Math.max(44,input.scrollHeight+2))+'px';
            send.disabled=busy||stale||!input.value.trim();
        }
        function changed(){
            if(input.value) drafts.set(scope,input.value); else drafts.delete(scope);
            resize();
        }
        input.value=drafts.get(scope)||'';
        input.oninput=changed;
        fitKeyboard(input,area.closest('.ib-frame'),log);
        resize();
        function schedule(delay=8000){
            clearTimeout(timer);
            if(area.isConnected)timer=setTimeout(()=>refresh(false),delay);
        }
        // Keep the live editor mounted across receipts, incoming texts and our own sends.
        async function refresh(afterSend){
            if(!area.isConnected)return;
            if(!valid() || (busy&&!afterSend) || (!afterSend && ($('#ib-dialog')?.open || $('#ib-tools')?.open))){
                schedule();return;
            }
            const ticket=++sequence;
            try{
                const next=await api('/threads/'+r.id);
                if(ticket!==sequence||!area.isConnected)return;
                if(!valid() || (!afterSend && ($('#ib-dialog')?.open || $('#ib-tools')?.open)))return;
                const wa=next.whatsapp;
                if(next.id!==r.id || !wa?.chat || wa.reason || wa.hint!==hint ||
                   next.person.id!==r.person.id || next.person.kind!==r.person.kind ||
                   next.remembered!==r.remembered || next.messages.at(-1)?.id<r.messages.at(-1).id){
                    stale=true;
                    resize();
                    reload();
                    return;
                }
                if(afterSend && next.messages.at(-1).id===r.messages.at(-1).id)throw Error('outdated');
                syncChat(next,afterSend);
                if(stale){stale=false;report('');}
            }catch(e){
                if(ticket!==sequence || !area.isConnected || e.message==='stale')return;
                if(afterSend || ['403','401','404'].includes(e.message)){
                    stale=true;
                    report(t('Actualiza el chat para comprobar el envío.','Refresh the chat to check the send status.'));
                }
            }finally{
                if(ticket===sequence){resize();schedule(afterSend?2500:8000);}
            }
        }
        async function submit(){
            const text=input.value.trim();
            if(!text||!valid()||busy||stale||send.disabled)return;
            const data={reply_to:r.whatsapp.reply_to,last_id:r.messages.at(-1).id,body:text,confirm:true};
            const quote=selected.get();
            if(quote)data.message_id=quote.id;
            else data.chat=true;
            selected.set(null);
            busy=true;
            sequence++;
            clearTimeout(timer);
            report('');
            input.value='';
            changed();
            input.focus({preventScroll:true});
            const pending=document.createElement('article');
            pending.className='outgoing ib-sending';
            const p=document.createElement('p'),status=document.createElement('small');
            p.dir='auto';p.textContent=text;
            status.textContent=t('Enviando…','Sending…');
            pending.append(p,status);
            log.append(pending);
            log.scrollTop=log.scrollHeight;
            try{
                const saved=await api('/whatsapp/threads/'+r.id+(quote?'/action':'/reply'),'POST',data);
                if(!area.isConnected)return;
                if(saved.state==='failed')report(label(saved.state,t,saved.meta_error_code));
                await refresh(true);
            }catch(err){
                if(!area.isConnected || err.message==='stale')return;
                // No silent retry. A failed connection may still have delivered the text.
                const rejected=['409','403','404','422'].includes(err.message);
                if(rejected && !input.value){input.value=text;selected.set(quote);changed();}
                stale=true;
                report(rejected?t('No se envió. Actualiza el chat y revisa tu mensaje.','Not sent. Refresh and review your message.'):
                    t('Envío sin confirmar. Revisa el historial antes de volver a enviar.','Unconfirmed. Check the conversation before sending again.'));
                schedule();
            }finally{
                pending.remove();
                busy=false;
                resize();
            }
        }
        send.onmousedown=e=>e.preventDefault();
        send.onclick=submit;
        input.onkeydown=e=>{
            if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!e.repeat&&matchMedia('(pointer:fine)').matches){
                e.preventDefault();
                submit();
            }
        };
        area.addEventListener('wa-update',()=>{
            if(!busy && valid())schedule(80);
        });
        schedule();
    }
    function mount({r,$,t,esc,date,dialog,api,reload,viewer,drafts,syncChat,reviewPending}){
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
            if(['sync','stop'].includes(id) && menu)menu.append(b);
            else area.append(b);
        };
        function paused(){
            const bar=document.createElement('div');
            bar.className='ib-wa-chat';
            bar.innerHTML='<textarea id="ib-wa-text" disabled rows="1"></textarea>'+
                '<button type="button" class="ib-primary" disabled id="ib-wa-send">➤</button>';
            bar.querySelector('textarea').placeholder=t('Escribe un mensaje…','Write a message…');
            bar.querySelector('textarea').setAttribute('aria-label',t('Mensaje de WhatsApp','WhatsApp message'));
            bar.querySelector('button').setAttribute('aria-label',t('Enviar por WhatsApp','Send via WhatsApp'));
            area.append(bar);
        }
        area.hidden=false;
        if(wa) {
            const hint=document.createElement('small');
            hint.textContent=({
                blocked:t('Baja registrada. Envíos bloqueados.','Opted out. Sending blocked.'),
                not_allowed:t('Destinatario sin autorización.','Recipient not authorized.'),
                ambiguous:t('Revisa las identidades vinculadas. Envío bloqueado.', 'Check linked identities. Sending blocked.'),
                changed:t('Revisa los mensajes recientes antes de responder.','Review recent messages before replying.'),
                expired:t('Ventana de 24 h cerrada.','24-hour window closed.'),
                unconfirmed:t('Envío pendiente de confirmación. Actualiza el chat.','Unconfirmed send. Refresh the chat.'),
                attempted:t('Respuesta registrada. Revisa su estado.','Reply recorded. Check its status.'),
                closed:t('Sin respuesta pendiente.','No reply pending.')
            })[wa.reason] || (source?t('Puedes responder hasta el ','Reply until ')+date(wa.until):t('Revisa el mensaje original.','Check the original message.'));
            if(wa.chat && !wa.reason)mountChat({r,$,t,api,area,drafts,valid,reload,syncChat,dialog,esc});
            else area.append(hint);
            if(wa.chat && wa.reason){
                if(wa.review_id){
                    hint.textContent=t('Hay mensajes privados de este número sin vincular.','This number has unlinked private messages.');
                    action(t('Revisar y responder','Review and reply'),reviewPending,'review-chat',true);
                }else if(wa.reason==='changed'){
                    action(t('Ver pendientes','View pending'),()=>$('#ib-wa-review')?.click(),'pending-list');
                }else if(wa.reason==='closed' && r.state==='resolved'){
                    hint.textContent=t('Conversación resuelta.','Conversation resolved.');
                    action(t('Reabrir','Reopen'),()=>$('#ib-toggle').click(),'reopen');
                }
                paused();
                // Resume after an inbound, receipt or review in another tab without closing a dialog.
                let timer,checking=false;
                const check=async()=>{
                    clearTimeout(timer);
                    if(checking)return;
                    if(!area.isConnected)return;
                    if(valid()&&!modal.open&&!$('#ib-tools')?.open&&!$('.ib-manual')?.open){
                        try{
                            checking=true;
                            const next=await api('/threads/'+r.id);
                            if(valid()&&!modal.open&&!$('#ib-tools')?.open&&!$('.ib-manual')?.open&&
                                (next.whatsapp?.reason!==wa.reason||next.whatsapp?.review_id!==wa.review_id||
                                 next.messages.at(-1)?.id!==r.messages.at(-1)?.id)){
                                reload();return;
                            }
                        }catch(e){if(e.message==='stale')return;}
                    }
                    checking=false;
                    if(area.isConnected)timer=setTimeout(check,12000);
                };
                area.addEventListener('wa-update',check);
                timer=setTimeout(check,12000);
            }
            if(!wa.chat && !wa.reason && source)action(t('Responder por WhatsApp','Reply on WhatsApp'),()=>open(false),'reply',true);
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
            if(r.channel==='whatsapp')paused();
        }
        if(!$('#ib-team'))action(t('Actualizar','Refresh'),reload,'sync');

        function open(stop){
            const identity=`<strong>${esc(r.person.name)}</strong> · ${esc(wa.hint)}`;
            const quote=`<div class="ib-wa-source">${identity}<p dir="auto">${esc(source?.body)}</p></div>`;
            const snapshot={reply_to:r.whatsapp.reply_to,last_id:r.messages.at(-1).id,confirm:true};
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
    return {mount,label,discard,fitKeyboard};
})();
