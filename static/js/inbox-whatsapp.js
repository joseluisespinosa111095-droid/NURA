/* Private review and explicit owner approval. No outbound provider calls. */
const InboxWhatsApp = (() => {
    function mount({$,t,esc,date,dialog,api,picker,viewer,linked}) {
        const entry=$('#ib-wa-review'), modal=$('#ib-dialog'), csrf=getCookie('csrf_token');
        const path='/whatsapp/pending';
        let timer, revision=0, polling=0, reviewing=false, active=true;
        const valid=()=>active && entry.isConnected && !document.hidden && viewer===currentUser &&
            viewer.role==='OWNER_ADMIN' && csrf===getCookie('csrf_token');
        const current=seq=>valid() && reviewing && modal.open && revision===seq;
        function closeReview() {
            if(!reviewing)return;
            reviewing=false;
            revision++;
            modal.replaceChildren();
            if(modal.open) modal.close();
        }
        function onClose(){ if(!modal.open)closeReview(); }
        function visibility(){
            clearTimeout(timer);
            polling++;
            if(!valid()){
                entry.hidden=true;
                closeReview();
            }else refresh();
        }
        async function refresh() {
            clearTimeout(timer);
            if(!valid())return;
            const ticket=++polling;
            try{
                const r=await api(path+'?summary=true');
                if(ticket!==polling || !valid())return;
                if(!r.enabled){entry.hidden=true;closeReview();return;}
                entry.textContent=t('WhatsApp · Por vincular','WhatsApp · To link')+' ('+r.count+')';
                entry.hidden=false;
            }catch(e){
                if(ticket!==polling || !valid())return;
                if(e.message==='401'||e.message==='403'){entry.hidden=true;closeReview();return;}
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
        function linkActions(eligible,create) {
            const once=create?t('Crear y vincular solo este mensaje','Create and link this message only'):
                t('Vincular solo este mensaje','Link this message only');
            const remember=create?t('Crear, vincular y recordar','Create, link and remember'):
                t('Vincular y recordar','Link and remember');
            return `<div class="ib-wa-decide">
                <p>${t('Tu equipo verá el mensaje en esta conversación.','Your team will see this message in this conversation.')}</p>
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
                                          {...data,confirm:true,remember});
                    if(!current(seq))return;
                    closeReview();
                    refresh();
                    linked(saved.id);
                } catch(err) {
                    if(!current(seq))return;
                    const warn=$('#ib-warning');
                    if(err.message==='409') {
                        warn.textContent=person?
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
                ${linkActions(m.phone?.length>=10&&!p.shared_phone,false)}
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
                    ${linkActions(true,true)}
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
        async function show(before){
            if(!valid())return;
            const seq=++revision;
            reviewing=true;
            dialog(t('WhatsApp · Por vincular','WhatsApp · To link'),`
                <small>${t('Verifica quién escribió. Elige una ficha o crea un cliente.',
                    'Verify the sender. Choose a contact or create a customer.')}</small>
                <button type="button" id="ib-wa-refresh">${t('Actualizar','Refresh')}</button>
                <div id="ib-wa-events" aria-live="polite">${t('Cargando…','Loading…')}</div>`);
            $('#ib-wa-refresh').onclick=()=>{refresh();show();};
            const box=$('#ib-wa-events');
            try{
                const r=await api(path+(before?'?before='+before:''));
                if(!current(seq))return;
                if(!r.enabled){entry.hidden=true;closeReview();return;}
                box.replaceChildren();
                if(!r.items.length)box.textContent=t('Sin mensajes por vincular.','No messages to link.');
                for(const m of r.items){
                    const button=document.createElement('button');
                    button.type='button';
                    button.className='ib-wa-source';
                    button.innerHTML=`<strong>${esc(sender(m))}</strong> · ${esc(date(m.created))}
                        <p dir="auto">${esc(m.body)}</p><span>${t('Elegir ficha','Choose contact')} ›</span>`;
                    button.onclick=()=>select(m);
                    const stop=document.createElement('button');
                    stop.type='button';
                    stop.className='ib-wa-optout';
                    stop.textContent=t('Registrar baja','Opt out');
                    stop.onclick=()=>withdraw(m,before);
                    const actions=document.createElement('div');
                    actions.className='ib-wa-options';
                    if(m.phone?.length>=10){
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
        entry.onclick=()=>show();
        modal.addEventListener('close',onClose);
        document.addEventListener('visibilitychange',visibility);
        window.addEventListener('pagehide',closeReview);
        refresh();
        return ()=>{
            active=false;
            clearTimeout(timer);
            closeReview();
            modal.removeEventListener('close',onClose);
            document.removeEventListener('visibilitychange',visibility);
            window.removeEventListener('pagehide',closeReview);
        };
    }
    return {mount};
})();
