/* Private review and explicit owner approval. Only the restricted operator can send to an approved, signed source. */
const InboxWhatsApp = (() => {
    function mount({$,t,esc,date,dialog,api,picker,viewer,linked,onQueue,onLive,quick,onPrivateSummary,onPrivateRead}) {
        const entry=$('#ib-wa-review'), modal=$('#ib-dialog'), csrf=getCookie('csrf_token');
        const path='/whatsapp/pending';
        let timer, revision=0, polling=0, reviewing=false, active=true;
        const valid=()=>active && entry.isConnected && !document.hidden && viewer===currentUser &&
            viewer.role==='OWNER_ADMIN' && csrf===getCookie('csrf_token');
        const current=seq=>valid() && reviewing && modal.open && revision===seq;
        let watch, cursor, retry;
        const isCursor=value=>typeof value==='string' && /^[a-f0-9]{32}$/.test(value);
        function stopWatch(){
            clearTimeout(retry);
            watch?.abort();
            watch=null;
        }
        function changed(){
            onLive();
            modal.querySelector('.ib-private')?.dispatchEvent(new Event('wa-update'));
        }
        // A single bounded long poll per visible pilot Inbox. Keep the ordinary
        // reconciliation timers during restarts, lost requests and offline use.
        async function listen(){
            if(watch || !valid() || !isCursor(cursor))return;
            const controller=watch=new AbortController();
            const deadline=setTimeout(()=>controller.abort(),28000);
            let delay=5000;
            try{
                const next=await api('/whatsapp/changes?after='+cursor,'GET',undefined,controller.signal);
                if(controller!==watch || !valid() || !isCursor(next.cursor))return;
                delay=500;
                if(next.cursor!==cursor){
                    cursor=next.cursor;
                    changed();
                    refresh();
                }
            }catch(e){
                if(['401','403','404','stale'].includes(e.message))cursor=null;
            }finally{
                clearTimeout(deadline);
                if(controller===watch){
                    watch=null;
                    if(valid() && cursor)retry=setTimeout(listen,delay);
                }
            }
        }
        function closeReview() {
            if(!reviewing)return;
            reviewing=false;
            revision++;
            modal.replaceChildren();
            if(modal.open) modal.close();
        }
        function onClose(){ if(!modal.open)closeReview(); }
        function visibility(){
            stopWatch();
            clearTimeout(timer);
            polling++;
            if(!valid()){
                entry.hidden=true;
                onQueue([]);
                closeReview();
            }else{
                if(cursor)changed();
                refresh();
            }
        }
        async function refresh() {
            clearTimeout(timer);
            if(!valid())return;
            const ticket=++polling;
            try{
                const r=await api(path+'?summary=true');
                if(ticket!==polling || !valid())return;
                onPrivateSummary?.(r);
                if(r.enabled && r.grouped && isCursor(r.cursor)){
                    if(!cursor)cursor=r.cursor;
                    if(!watch){clearTimeout(retry);listen();}
                }else{stopWatch();cursor=null;}
                if(!r.enabled){onQueue([]);entry.hidden=true;closeReview();return;}
                entry.textContent=t('WhatsApp · Por vincular','WhatsApp · To link')+' ('+r.count+')';
                entry.hidden=false;
                entry.classList.toggle('ib-grouped',!!r.grouped);
                const chip=$('#ib-private');
                chip.hidden=!r.grouped;
                chip.textContent=t('Sin registrar','Unregistered')+(r.count?' · '+r.count:'');
                if(r.grouped && r.count){
                    const q=await api(path);
                    if(ticket!==polling||!valid())return;
                    onQueue(q.grouped?q.items:[]);
                }else onQueue([]);
            }catch(e){
                if(ticket!==polling || !valid())return;
                onQueue([]);
                if(e.message==='401'||e.message==='403'){onPrivateSummary?.(null);stopWatch();cursor=null;entry.hidden=true;closeReview();return;}
                entry.classList.remove('ib-grouped');
                entry.textContent=t('WhatsApp · Reintentar','WhatsApp · Retry');
                entry.hidden=false;
            }
            timer=setTimeout(refresh,20000);
        }
        const sender=m=>m.phone?'+'+m.phone:t('Sin teléfono · ID …','No phone · ID …')+m.sender_hint;
        function warning(e){
            const conflict=['404','409'].includes(e.message);
            $('#ib-warning').textContent=conflict?
                t('El mensaje o la ficha cambió. Vuelve a la lista y revisa el vínculo.',
                  'The message or contact changed. Return to the list to check the link.'):
                t('No se pudo confirmar la operación. Actualiza la lista antes de continuar.',
                  'Could not confirm the result. Refresh the list before continuing.');
        }
        function linkActions(eligible,create,m) {
            const once=m.history?t('Vincular conversación','Link conversation'):create?t('Crear y vincular solo este mensaje','Create and link this message only'):
                t('Vincular solo este mensaje','Link this message only');
            const remember=create?t('Crear, vincular y recordar','Create, link and remember'):
                t('Vincular y recordar','Link and remember');
            return `<div class="ib-wa-decide">
                <p>${m.history?t('Tu equipo verá la conversación completa. Mensajes incluidos · ','Your team will see the whole conversation. Messages included · ')+m.total:t('Tu equipo verá el mensaje en esta conversación.','Your team will see this message in this conversation.')}</p>
                ${eligible?`<small>${t('Recuerda el vínculo solo si verificaste que el número es personal. Los mensajes nuevos irán a este chat. Puedes dejar de recordarlo en cualquier momento.',
                    'Remember only if you verified that this number belongs to one person. New messages will go to this chat. You can forget the link at any time.')}</small>
                    <button type="button" class="ib-primary" id="ib-wa-remember">${remember}</button>`:''}
                <button type="button" id="ib-wa-confirm">${once}</button>
            </div>`;
        }
        function bindActions(m,seq,person) {
            const form=$('#ib-wa-create-form');
            let busy=false;
            async function save(remember) {
                if(busy||!current(seq)||(form&&!form.reportValidity()))return;
                const data=person?{kind:person.kind,contact_id:person.id,code:person.code}:{
                    first_name:form.elements.first_name.value.trim(),
                    last_name:form.elements.last_name.value.trim(),
                    email:form.elements.email.value.trim()||null
                };
                const buttons=modal.querySelectorAll('button:not(#ib-close)');
                busy=true;
                buttons.forEach(b=>b.disabled=true);
                try {
                    const saved=await api(path+'/'+m.id+(person?'/link':'/customer'),'POST',
                                          {...data,confirm:true,remember,history:m.history});
                    if(!current(seq))return;
                    closeReview();
                    refresh();
                    linked(saved.id);
                } catch(err) {
                    if(!current(seq))return;
                    const warn=$('#ib-warning');
                    if(err.message==='409') {
                        warn.textContent=m.history?
                            t('Vuelve a abrir el chat y revisa el historial, la ficha y posibles bajas. No se guardó ningún cambio.',
                              'Reopen the chat and review the history, contact and opt-outs. No changes were saved.'):person?
                            t('No se pudo guardar el vínculo. Revisa la ficha, posibles números compartidos o una baja. Puedes vincular solo este mensaje tras verificar la identidad.',
                              'Check the contact, shared numbers and opt-outs. After verifying identity you can link this message only.'):
                            t('Revisa si el teléfono o correo ya tiene ficha, o si hay una baja. No se creó otro cliente.',
                              'Check for an existing phone, email or opt-out. No new customer was created.');
                    } else if(err.message==='422'){
                        warn.textContent=t('Revisa el nombre, los apellidos y el correo.','Check the first name, last name and email.');
                    } else warning(err);
                    busy=false;
                    buttons.forEach(b=>b.disabled=false);
                    warn.scrollIntoView({block:'nearest'});
                }
            }
            $('#ib-wa-confirm').onclick=()=>save(false);
            const remember=$('#ib-wa-remember');
            if(remember)remember.onclick=()=>save(true);
            if(form)form.onsubmit=e=>e.preventDefault();
            $('#ib-wa-return').onclick=()=>show();
            $('#ib-wa-change').onclick=()=>select(m);
            modal.scrollTop=0;
        }
        function confirmLink(m,p) {
            if(!valid()||!reviewing)return;
            const seq=++revision;
            dialog(t('Confirmar vínculo','Confirm link'),`
                <div class="ib-wa-source"><strong>${esc(sender(m))}</strong> · ${esc(date(m.created))}
                <p dir="auto">${esc(m.body)}</p></div>
                <strong>${esc(p.name)}</strong>
                <p>${esc(p.code)} · ${esc(p.phone||t('Sin teléfono','No phone'))}</p>
                ${p.shared_phone?'<strong>'+t('Teléfono compartido. Verifica la identidad.','Shared phone. Check identity.')+'</strong>':''}
                ${linkActions(m.phone?.length>=10&&!p.shared_phone&&!p.remembered,false,m)}
                <button type="button" id="ib-wa-change">${t('Cambiar ficha','Change contact')}</button>
                <button type="button" id="ib-wa-return">${t('Volver a la lista','Back to list')}</button>`);
            bindActions(m,seq,p);
        }
        function create(m) {
            if(!valid()||!reviewing)return;
            const seq=++revision;
            const request=t('¡Hola! Para registrarte, ¿me compartes tu nombre y apellidos? Si quieres, también puedes incluir tu correo electrónico.',
                'Hi! Could you share your first and last name so I can register you? You can also include your email if you like.');
            dialog(t('Nuevo cliente','New customer'),`
                <form id="ib-wa-create-form" autocomplete="off">
                    <label>${t('WhatsApp de origen','Incoming WhatsApp number')}
                        <input readonly dir="ltr" value="${esc(sender(m))}"></label>
                    <label>${t('Nombre(s)','First name')}<input required name="first_name" maxlength="50"></label>
                    <label>${t('Apellidos','Last name')}<input required name="last_name" maxlength="75"></label>
                    <label>${t('Correo electrónico (opcional)','Email (optional)')}
                        <input type="email" name="email" maxlength="255"></label>
                    <details><summary>${t('¿Te faltan datos?','Missing details?')}</summary>
                        <textarea aria-label="${t('Texto para pedir datos','Text to request details')}" rows="4" readonly>${esc(request)}</textarea>
                        <button id="ib-wa-copy" type="button">${t('Copiar texto','Copy text')}</button>
                        <small role="status">${t('NURA no enviará este texto.','NURA will not send this text.')}</small>
                    </details>
                    ${linkActions(true,true,m)}
                </form>
                <button type="button" id="ib-wa-change">${t('Buscar ficha existente','Find existing contact')}</button>
                <button type="button" id="ib-wa-return">${t('Volver','Back')}</button>`);
            $('#ib-wa-copy').onclick=async()=>{
                const status=$('#ib-wa-create-form [role=status]');
                try {
                    await navigator.clipboard.writeText(request);
                    status.textContent=t('Copiado. No se envió ningún mensaje.','Copied. No message was sent.');
                } catch {
                    if(!current(seq))return;
                    $('#ib-wa-create-form textarea').select();
                    status.textContent=t('Selecciona Copiar en tu dispositivo.','Choose Copy on your device.');
                }
            };
            bindActions(m,seq,null);
        }
        function select(m){
            if(!valid()||!reviewing)return;
            const seq=++revision;
            picker(p=>{if(current(seq))confirmLink(m,p);});
            const input=$('#ib-find');
            if(m.phone){
                input.value=m.phone.length===11&&m.phone.startsWith('1')?m.phone.slice(1):m.phone;
                input.select();
                input.dispatchEvent(new Event('input'));
            }
            if(m.phone?.length>=10){
                const add=document.createElement('button');
                add.type='button';
                add.textContent=t('+ Crear cliente','+ Create customer');
                add.onclick=()=>create(m);
                $('#ib-results').after(add);
            }
        }
        function withdraw(m,before) {
            if(!valid() || !reviewing)return;
            const seq=++revision;
            dialog(t('Registrar baja','Opt out'),`
                <strong>${esc(sender(m))}</strong>
                <p dir="auto" class="ib-preview">${esc(m.body)}</p>
                <p>${t('Se bloquearán las respuestas y los recordatorios de este número. El mensaje seguirá en la lista privada sin vincularse a una ficha.',
                    'Replies and reminders from this number will be blocked. The message stays in the private queue without linking it to a contact.')}</p>
                <button type="button" id="ib-wa-return">${t('Volver','Back')}</button>
                <button type="button" id="ib-wa-withdraw" class="ib-primary">${t('Confirmar baja','Confirm opt-out')}</button>`);
            $('#ib-wa-return').onclick=()=>show(before);
            $('#ib-wa-withdraw').onclick=async e=>{
                if(!current(seq) || e.currentTarget.disabled)return;
                e.currentTarget.disabled=true;
                try{
                    await api(path+'/'+m.id+'/stop','POST',{confirm:true});
                    if(!current(seq))return;
                    dialog(t('Baja registrada','Opt-out recorded'),`
                        <p>${t('El mensaje sigue en la lista privada.','The message stays in the private queue.')}</p>
                        <button type="button" id="ib-wa-return">${t('Volver a la lista','Back to list')}</button>`);
                    $('#ib-wa-return').onclick=()=>show(before);
                }catch(err){if(current(seq))warning(err);}
            };
        }
        async function chat(m,person){
            const seq=++revision, base=path+'/'+m.id, key=m.phone, label=sender(m);
            dialog(esc(label),`<div class="ib-private">
                <div class="ib-private-head"><button type="button" id="ib-wa-return">‹ ${t('Por vincular','To link')}</button>
                    <strong>${person?t('Por vincular','To link'):t('Sin registrar','Unregistered')}</strong></div>
                <div class="ib-log" role="log"></div>
                <div class="ib-wa-chat">
                    <button type="button" id="ib-private-plus" aria-expanded="false" aria-label="${t('Acciones','Actions')}">+</button>
                    <textarea id="ib-pending-text" rows="1" maxlength="3000" dir="auto"></textarea>
                    <button type="button" id="ib-pending-send" class="ib-primary" disabled>
                        <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true"><path d="M2 3l20 9-20 9 2-8 10-1-10-1z"/></svg>
                    </button>
                </div>
                <small role="status"></small>
                <div id="ib-private-tools" hidden><div class="ib-private-options">
                    <button type="button" id="ib-private-file">${t('Adjuntar','Attach')}</button>
                    <button type="button" id="ib-private-voice">${t('Nota de voz','Voice note')}</button>
                </div><div class="ib-private-options">
                    <button type="button" id="ib-private-quick">${t('Respuestas rápidas','Quick replies')}</button>
                    <button type="button" id="ib-wa-request">${t('Pedir nombre','Ask for name')}</button>
                    <button type="button" id="ib-wa-refresh">${t('Actualizar','Refresh')}</button>
                </div>
                <div class="ib-private-options">
                    <button type="button" class="ib-wa-new" ${person?'hidden':''}>${t('+ Crear cliente','+ Create customer')}</button>
                    <button type="button" id="ib-pending-link">${person?t('Vincular a ','Link to ')+esc(person.name):t('Vincular ficha','Link contact')}</button>
                </div></div></div>`);
            const more=$('#ib-private-plus'),actions=$('#ib-private-tools');
            function toggleTools(open){
                actions.hidden=!open;
                more.setAttribute('aria-expanded',String(open));
            }
            more.onclick=()=>toggleTools(actions.hidden);
            const box=modal.querySelector('.ib-private'),log=box.querySelector('.ib-log');
            InboxConversation.previews(log,api);
            const clock=document.createElement('span');
            clock.className='ib-window';
            box.querySelector('.ib-private-head strong').append(clock);
            const input=$('#ib-pending-text'),send=$('#ib-pending-send'),ask=$('#ib-wa-request');
            const add=box.querySelector('.ib-wa-new'),link=$('#ib-pending-link'),status=box.querySelector('[role=status]');
            const ready=()=>current(seq)&&box.isConnected;
            let pending=null,busy=false,ticket=0,timeout;
            const time=v=>new Date(v).toLocaleTimeString(t('es-MX','en-US'),{hour:'numeric',minute:'2-digit'});
            input.placeholder=t('Escribe un mensaje…','Write a message…');
            input.setAttribute('aria-label',t('Mensaje de WhatsApp','WhatsApp message'));
            send.title=t('Enviar por WhatsApp','Send via WhatsApp');
            send.setAttribute('aria-label',send.title);
            function controls(){
                const off=!pending||!!pending.reason;
                input.disabled=ask.disabled=off;
                $('#ib-private-file').disabled=$('#ib-private-voice').disabled=$('#ib-private-quick').disabled=off||busy;
                send.disabled=off||busy||!input.value.trim();
                link.disabled=add.disabled=!pending||busy;
                input.style.height='auto';
                input.style.height=Math.min(98,Math.max(44,input.scrollHeight+2))+'px';
            }
            function display(r,follow){
                if(r.phone!==key)throw Error('409');
                pending=r;
                clock.textContent=r.reason?'':InboxConversation.remaining(r.until,t);
                const bottom=log.scrollHeight-log.scrollTop-log.clientHeight<60;
                const html=r.messages.map(x=>`<article class="${x.direction==='incoming'?'incoming':'outgoing'}">
                      <p dir="auto">${esc(x.body)}</p>${InboxMedia.link(x.media,t,esc)}<small>${x.delivery?esc(InboxReplies.label(x.delivery,t,x.meta_error_code))+' · ':''}${esc(time(x.created))}</small></article>`).join('');
                if(html!==logHTML){log.innerHTML=html;logHTML=html;if(bottom||follow)log.scrollTop=log.scrollHeight;}
                status.textContent=({
                    blocked:t('Baja registrada.','Opted out.'),
                    expired:t('Ventana de 24 h cerrada.','24-hour window closed.'),
                    ambiguous:t('Verifica la identidad del remitente.','Check sender identity.'),
                    unconfirmed:t('Envío pendiente de confirmación.','Unconfirmed send.')
                })[r.reason] || (r.reason?t('Solo recepción','Receive only'):'');
                m.history={event_ids:r.event_ids,last_reply:r.last_reply};
                m.total=r.messages.length;
                if(!$('#ib-quick-dialog')?.open)onPrivateRead?.(r.event_ids||[]);
            }
            let logHTML='';
            async function update(follow=false){
                if(!ready()||busy)return;
                const tick=++ticket;
                clearTimeout(timeout);
                try{
                    const r=await api(base+'/chat');
                    if(ready()&&tick===ticket)display(r,follow);
                }catch(e){
                    if(ready()&&tick===ticket){
                        pending=null;
                        warning(e);
                        if(!['401','403','404','409','stale'].includes(e.message))
                            timeout=setTimeout(()=>update(),7000);
                    }
                }finally{
                    if(ready()&&tick===ticket){
                        controls();
                        if(pending)timeout=setTimeout(()=>update(),7000);
                    }
                }
            }
            $('#ib-wa-return').onclick=()=>show();
            $('#ib-wa-refresh').onclick=()=>update(true);
            ask.onclick=()=>{
                toggleTools(false);
                if(!input.value.trim())input.value=t('¡Hola! ¿Me compartes tu nombre y apellidos para registrarte?',
                    'Hi! Could you share your first and last name so I can register you?');
                input.focus();controls();
            };
            link.onclick=()=>person?confirmLink(m,person):select(m);
            add.onclick=()=>create(m);
            input.onfocus=()=>toggleTools(false);
            input.oninput=controls;
            for(const mode of ['file','voice']){
                $('#ib-private-'+mode).onclick=()=>{
                    if(!ready()||busy||!pending||pending.reason)return;
                    toggleTools(false);
                    InboxMedia.open({root:modal.closest('#tab-inbox'),api,t,mode,base,recipient:label,
                        snapshot:{history:m.history},done:()=>{if(ready()){update(true);refresh();}}});
                };
            }
            const openQuick=quick?.(input);
            $('#ib-private-quick').onclick=()=>{toggleTools(false);openQuick?.();};
            InboxReplies.fitKeyboard(input,modal,log);
            send.onmousedown=e=>e.preventDefault();
            send.onclick=async()=>{
                const body=input.value.trim();
                if(!ready()||busy||send.disabled||!body||!pending||pending.reason)return;
                busy=true;ticket++;clearTimeout(timeout);
                input.value='';controls();input.focus();
                status.textContent=t('Enviando…','Sending…');
                $('#ib-warning').textContent='';
                try{
                    await api(base+'/reply','POST',{body,confirm:true,history:m.history});
                }catch(e){
                    if(!ready())return;
                    const rejected=['409','403','422','404'].includes(e.message);
                    if(rejected&&!input.value)input.value=body;
                    $('#ib-warning').textContent=rejected?t('No se envió. Revisa la conversación.','Not sent. Check the conversation.'):
                        t('Sin confirmar. Revisa el historial antes de volver a enviar.','Unconfirmed. Check the transcript before sending again.');
                }finally{busy=false;}
                await update(true);
                refresh();
            };
            input.onkeydown=e=>{
                if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!e.repeat&&matchMedia('(pointer:fine)').matches){
                    e.preventDefault();send.click();
                }
            };
            box.addEventListener('wa-update',()=>update());
            controls();await update(true);
        }
        async function show(before){
            if(!valid())return;
            const seq=++revision;
            reviewing=true;
            dialog(t('WhatsApp · Por vincular','WhatsApp · To link'),`
                <small>${t('Abre una conversación para identificar al remitente y vincular su ficha.',
                    'Open a conversation to identify the sender and link a contact.')}</small>
                <button type="button" id="ib-wa-refresh">${t('Actualizar','Refresh')}</button>
                <div id="ib-wa-events" aria-live="polite">${t('Cargando…','Loading…')}</div>`);
            $('#ib-wa-refresh').onclick=()=>{refresh();show();};
            const box=$('#ib-wa-events');
            try{
                const r=await api(path+(before?'?before='+before:''));
                if(!current(seq))return;
                if(!r.enabled){onQueue([]);entry.hidden=true;closeReview();return;}
                box.replaceChildren();
                if(!r.items.length)box.textContent=t('Sin mensajes por vincular.','No messages to link.');
                for(const m of r.items){
                    const button=document.createElement('button');
                    button.type='button';
                    button.className='ib-wa-source';
                    button.innerHTML=`<strong>${esc(sender(m))}</strong> · ${esc(date(m.created))}
                        <p dir="auto">${esc(m.body)}</p><span>${r.grouped?t('Sin registrar · Abrir chat','Unregistered · Open chat'):t('Elegir ficha','Choose contact')} ›</span>`;
                    button.onclick=()=>r.grouped?chat(m):select(m);
                    const stop=document.createElement('button');
                    stop.type='button';
                    stop.className='ib-wa-optout';
                    stop.textContent=t('Registrar baja','Opt out');
                    stop.onclick=()=>withdraw(m,before);
                    const actions=document.createElement('div');
                    actions.className='ib-wa-options';
                    if(!r.grouped && m.phone?.length>=10){
                        const add=document.createElement('button');
                        add.type='button';
                        add.className='ib-wa-new';
                        add.textContent=t('+ Crear cliente','+ Create customer');
                        add.onclick=()=>create(m);
                        actions.append(add);
                    }
                    actions.append(stop);
                    box.append(button,actions);
                }
                if(r.more){
                    const next=document.createElement('button');
                    next.type='button';
                    next.textContent=t('Ver anteriores','See earlier messages');
                    next.onclick=()=>show(r.items.at(-1).id);
                    box.append(next);
                }
                modal.scrollTop=0;
            }catch(e){
                if(current(seq)){box.replaceChildren();warning(e);}
            }
        }
        // Load private data only through the owner's review endpoint. A thread
        // can suggest a destination for confirmation, never publish the history.
        async function openPrivate(id,person){
            if(!valid())return;
            reviewing=true;
            const seq=++revision;
            dialog(t('WhatsApp privado','Private WhatsApp'),'<p>'+t('Cargando…','Loading…')+'</p>');
            try{
                const r=await api(path);
                if(!current(seq))return;
                const row=r.grouped&&r.items.find(m=>m.id===id);
                if(!row)return show();
                if(person){
                    try{
                        const p=await api('/directory/'+person.kind+'/'+person.id);
                        if(!current(seq))return;
                        if(p.kind===person.kind&&p.id===person.id&&p.code)
                            return chat(row,{...p,remembered:person.remembered});
                    }catch(e){if(!current(seq))return;}
                }
                return chat(row);
            }catch(e){if(current(seq))warning(e);}
        }
        entry.onclick=()=>show();
        modal.addEventListener('close',onClose);
        document.addEventListener('visibilitychange',visibility);
        window.addEventListener('pagehide',stopWatch);
        window.addEventListener('pagehide',closeReview);
        refresh();
        return {openPrivate,stop:()=>{
            active=false;
            stopWatch();
            clearTimeout(timer);
            closeReview();
            modal.removeEventListener('close',onClose);
            document.removeEventListener('visibilitychange',visibility);
            window.removeEventListener('pagehide',stopWatch);
            window.removeEventListener('pagehide',closeReview);
        }};
    }
    return {mount};
})();
