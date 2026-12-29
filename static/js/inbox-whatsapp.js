/* Read-only provider channel. An owner must release each message to a team thread. */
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
        function confirmLink(m,p) {
            if(!valid()||!reviewing)return;
            const seq=++revision;
            dialog(t('Confirmar vínculo','Confirm link'),`
                <div class="ib-wa-source"><strong>${esc(sender(m))}</strong> · ${esc(date(m.created))}
                <p dir="auto">${esc(m.body)}</p></div>
                <strong>${esc(p.name)}</strong>
                <p>${esc(p.code)} · ${esc(p.phone||t('Sin teléfono','No phone'))}</p>
                ${p.shared_phone?'<strong>'+t('Teléfono compartido. Verifica la identidad.','Shared phone. Check identity.')+'</strong>':''}
                <p>${t('El equipo verá este mensaje en la ficha elegida. Los mensajes futuros se revisarán por separado.',
                    'The team will see this message on the selected contact. Future messages require separate review.')}</p>
                <button type="button" id="ib-wa-change">${t('Cambiar ficha','Change contact')}</button>
                <button type="button" class="ib-primary" id="ib-wa-confirm">${t('Vincular mensaje','Link message')}</button>
                <button type="button" id="ib-wa-return">${t('Volver a la lista','Back to list')}</button>`);
            $('#ib-wa-return').onclick=()=>show();
            $('#ib-wa-change').onclick=()=>select(m);
            $('#ib-wa-confirm').onclick=async e=>{
                if(!current(seq)||e.currentTarget.disabled)return;
                e.currentTarget.disabled=$('#ib-wa-change').disabled=true;
                try{
                    const saved=await api(path+'/'+m.id+'/link','POST',{
                        kind:p.kind,contact_id:p.id,code:p.code,confirm:true
                    });
                    if(!current(seq))return;
                    closeReview();
                    refresh();
                    linked(saved.id);
                }catch(err){
                    if(current(seq))warning(err);
                }
            };
        }
        function select(m){
            if(!valid()||!reviewing)return;
            const seq=++revision;
            picker(p=>{if(current(seq))confirmLink(m,p);});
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
                <small>${t('Solo recepción. Revisa quién escribió antes de vincular cada mensaje.',
                    'Receive only. Check the sender before linking each message.')}</small>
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
                    box.append(button,stop);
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
