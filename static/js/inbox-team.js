/* Per-session shared Inbox. Counters cover approved incoming messages only. */
const InboxTeam = (() => {
    function elapsed(seconds, t) {
        const min = Math.max(0, Math.floor(seconds / 60));
        if (!min) return t('Menos de 1 min','Under 1 min');
        if (min < 60) return min + ' min';
        if (min < 1440) return Math.floor(min/60) + ' h ' + min%60 + ' min';
        return Math.floor(min/1440) + ' d ' + Math.floor(min%1440/60) + ' h';
    }
    function timing(item, t) {
        if (item.waiting_since && item.state !== 'resolved')
            return t('En espera · ','Waiting · ') + elapsed((Date.now()-Date.parse(item.waiting_since))/1000,t);
        return Number.isFinite(item.response_seconds)
            ? t('Última respuesta en ','Last reply in ') + elapsed(item.response_seconds,t) : '';
    }
    function label(item, viewer, t) {
        if (!item.assigned_user_id) return t('Sin asignar','Unassigned');
        if (viewer.id === item.assigned_user_id) return t('Tú','You');
        return item.assigned_name || t('Usuario ','User ') + item.assigned_user_id;
    }
    function row(item, viewer, t, esc) {
        const metric = timing(item,t);
        return '<small>' + esc([label(item,viewer,t), metric].filter(Boolean).join(' · ')) + '</small>';
    }
    function connect({viewer,root,$,t,api,dialog,error,list,openThread}) {
        const badge = document.getElementById('ib-count'), csrf = getCookie('csrf_token');
        let timer, closed=false, ticket=0, previous, focused;
        const valid = () => !closed && viewer===currentUser && csrf===getCookie('csrf_token');
        const active = () => root.classList.contains('active') && !!$('#ib-list');
        const current = view => valid() && active() && view?.bar.isConnected;
        let audio, sound=false, latest=[], highWater=null;
        const seen=new Set();
        function paint(){
            const shared=previous?.unread||0;
            const privateCount=latest.filter(id=>!seen.has(id)).length;
            const total=shared+privateCount;
            badge.hidden=!total;
            badge.textContent=total?String(total):'';
            badge.setAttribute('aria-label',shared+t(' sin leer',' unread')+
                (privateCount?', '+privateCount+t(' sin registrar sin leer',' unregistered unread'):''));
        }
        function chime(){
            if(!sound || !valid() || document.hidden || audio?.state!=='running')return;
            try{
                const tone=audio.createOscillator(), gain=audio.createGain(), now=audio.currentTime;
                tone.frequency.value=740;
                gain.gain.setValueAtTime(.001,now);
                gain.gain.exponentialRampToValueAtTime(.08,now+.015);
                gain.gain.exponentialRampToValueAtTime(.001,now+.20);
                tone.connect(gain);gain.connect(audio.destination);
                tone.start();tone.stop(now+.21);
            }catch{}
        }
        function installSound(){
            const button=$('#ib-sound');
            if(!button)return;
            function label(){
                button.setAttribute('aria-pressed',String(sound));
                button.textContent=sound?t('Sonido activo','Sound on'):t('Activar sonido','Enable sound');
            }
            label();
            button.onclick=async()=>{
                if(sound){sound=false;label();return;}
                try{
                    button.disabled=true;
                    audio??=new (window.AudioContext||window.webkitAudioContext)();
                    await audio.resume();
                    if(!valid()||!button.isConnected)return;
                    sound=audio.state==='running';
                    if(!sound)throw Error();
                    label();chime();
                }catch{if(valid())NuraUI.toast(t('Sonido no disponible.','Sound unavailable.'));}
                finally{button.disabled=false;}
            };
        }
        function privateSummary(r){
            if(!valid()||viewer.role!=='OWNER_ADMIN'||document.hidden)return;
            const enabled=r?.enabled&&r.grouped&&Array.isArray(r.latest_ids);
            latest=enabled?r.latest_ids.filter(Number.isSafeInteger):[];
            const newest=Math.max(0,...latest);
            if(enabled && highWater!==null && newest>highWater){
                NuraUI.toast(t('Nuevo mensaje en Sin registrar.','New message in Unregistered.'));
                chime();
            }
            highWater=enabled?Math.max(highWater||0,newest):null;
            paint();
        }
        function readPrivate(ids){
            if(!valid()||document.hidden||!active())return;
            for(const id of ids)seen.add(id);
            paint();
        }
        function reset() {
            previous=undefined;latest=[];highWater=null;
            badge.textContent='';
            badge.hidden=true;
            badge.removeAttribute('aria-label');
        }
        function tick() {
            clearTimeout(timer);
            if(valid() && !document.hidden) timer=setTimeout(()=>refresh(true),25000);
        }
        async function refresh(periodic=false, silent=false) {
            clearTimeout(timer);
            const seq=++ticket;
            if(!valid()){reset();return;}
            if(document.hidden)return;
            const view=current(focused)?focused:null;
            try {
                const result=await api('/summary'+(view?'?thread_id='+view.item.id:''));
                if(seq!==ticket || !valid() || document.hidden)return;
                if(result.user_id!==viewer.id || result.tenant_id!==viewer.tenant_id){reset();return;}

                const arrived=previous && (result.unread>previous.unread || result.latest>(previous.latest||0));
                previous=result;
                paint();
                if(arrived&&!silent){NuraUI.toast(t('Tienes mensajes nuevos en Inbox.','New messages in Inbox.'));chime();}
                if(periodic && !active() && viewer.role==='OWNER_ADMIN'){
                    try{
                        const r=await api('/whatsapp/pending?summary=true');
                        if(seq===ticket && !active())privateSummary(r);
                    }catch(e){
                        if(seq===ticket && ['401','403'].includes(e.message))privateSummary(null);
                    }
                }
                if(current(view)){
                    const incoming=result.thread_latest>view.last;
                    view.bar.querySelector('small').textContent=timing(view.item,t);
                    if(incoming) promptRefresh(view,t('Ver nuevos','View new'));
                }
                // Keep the open transcript and both kinds of drafts intact.
                if(periodic && active() && !$('#ib-list').contains(document.activeElement)) list();
            } catch(e) {
                if(seq===ticket && valid() && ['401','403'].includes(e.message))reset();
            } finally {
                if(seq===ticket)tick();
            }
        }
        function promptRefresh(view,text) {
            const button=view.bar.querySelector('#ib-reload');
            button.textContent=text;
            button.classList.add('ib-primary');
        }
        function sync(items) {
            if(!current(focused))return;
            const item=items.find(x=>x.id===focused.item.id);
            if(item && (item.revision!==focused.item.revision ||
                item.assigned_user_id!==focused.item.assigned_user_id))
                promptRefresh(focused,t('Ver cambio','View change'));
        }
        function visible() {
            if(document.hidden){clearTimeout(timer);ticket++;return;}
            if(!valid()){reset();return;}
            if(current(focused) && focused.item.unread) mark(focused);
            else refresh(true);
        }
        async function mark(view) {
            if(!current(view) || document.hidden || !view.last || !view.item.unread || view.busy)return;
            view.busy=true;
            const unread=$("#ib-mark-unread");
            if(unread)unread.disabled=true;
            try {
                await api('/threads/'+view.item.id+'/read','POST',{last_id:view.last});
                if(!valid() || !active())return;
                view.item.unread=0;
                list();
                refresh();
            } catch(e) {
                if(current(view) && e.message!=='stale'){
                    $('#ib-issue').textContent=t('No se guardó la lectura. Actualiza para reintentar.',
                        'Read status was not saved. Refresh to retry.');
                }
            } finally {view.busy=false;if(unread)unread.disabled=false;}
        }
        async function roster(select, filter) {
            const result=await api('/team');
            if(!valid() || !select.isConnected || result.user_id!==viewer.id)return;
            for(const member of result.items){
                if(filter && member.id===viewer.id)continue;
                const name=member.name || t('Usuario','User');
                const text=member.id===viewer.id?t('Asignarme','Assign to me'):name+' · #'+member.id;
                select.add(new Option(text,member.id));
            }
        }
        async function enter() {
            installSound();
            focused=null;
            refresh();
            const select=$('#ib-assignee');
            try {await roster(select,true);}
            catch(e){if(select.isConnected)error(e);}
        }
        async function edit(view) {
            if(!current(view) || document.hidden)return;
            const r=view.item, claim=!r.assigned_user_id && viewer.role!=='OWNER_ADMIN';
            const modal=dialog(t('Responsable','Assignee'),`
                <label>${t('Asignar conversación','Assign conversation')}
                <select id="ib-target" disabled></select></label>
                <p>${t('El historial sigue visible para el equipo.','The team can still view the history.')}</p>
                <button type="button" id="ib-apply" class="ib-primary" disabled>${t('Confirmar','Confirm')}</button>`);
            const select=$('#ib-target'), save=$('#ib-apply'), warning=$('#ib-warning');
            const here=()=>current(view) && modal.open && select.isConnected;
            try {
                if(claim) select.add(new Option(t('Asignarme','Assign to me'),viewer.id));
                else {
                    select.add(new Option(t('Sin asignar','Unassigned'),''));
                    await roster(select,false);
                    if(!here())return;
                    select.value=r.assigned_user_id || '';
                    select.disabled=false;
                }
                select.onchange=()=>{save.disabled=select.selectedIndex<0 || (Number(select.value)||null)===r.assigned_user_id;};
                select.onchange();
            } catch(e){if(here())error(e,warning);return;}
            save.onclick=async()=>{
                if(!here() || document.hidden || save.disabled)return;
                save.disabled=select.disabled=true;
                try {
                    await api('/threads/'+r.id+'/assignment','PATCH',
                        {assigned_user_id:Number(select.value)||null,revision:r.revision});
                    if(!here())return;
                    modal.close();
                    list();
                    openThread(r.id);
                } catch(e){
                    if(!here())return;
                    if(e.message==='409'){
                        warning.textContent=t('El responsable cambió. Cierra y actualiza la conversación.',
                            'The assignee changed. Close and refresh the conversation.');
                        promptRefresh(view,t('Ver cambio','View change'));
                    } else {
                        error(e,warning);
                        save.disabled=false;
                        select.disabled=claim;
                    }
                }
            };
        }
        function clearView(){focused=null;}
        function show(item) {
            clearView();
            const bar=$('#ib-team');
            if(!bar || !valid())return;
            const view=focused={item,bar,last:item.messages.at(-1)?.id};
            const mine=item.assigned_user_id===viewer.id;
            const manage=viewer.role==='OWNER_ADMIN' || !item.assigned_user_id || mine;
            const who=document.createElement(manage?'button':'strong');
            who.textContent=!item.assigned_user_id
                ? (viewer.role==='OWNER_ADMIN'?t('Asignar','Assign'):t('Asignarme','Assign to me'))
                : label(item,viewer,t)+(manage?' ▾':'');
            who.title=t('Responsable · ','Assignee · ')+label(item,viewer,t);
            if(manage){who.type='button';who.id='ib-assign';who.onclick=()=>edit(view);}
            const metric=document.createElement('small');
            metric.textContent=timing(item,t);
            const reload=document.createElement('button');
            reload.id='ib-reload';
            reload.type='button';
            reload.textContent=t('Actualizar','Refresh');
            reload.onclick=()=>{if(current(view)){list();openThread(item.id);}};
            bar.append(who,metric,reload);
            if(item.unread)mark(view);
        }
        document.addEventListener('visibilitychange',visible);
        tick();
        function stop(){
            closed=true;
            audio?.close().catch(()=>{});seen.clear();
            ticket++;
            clearTimeout(timer);
            document.removeEventListener('visibilitychange',visible);
            reset();
        }
        return {enter,show,sync,clearView,stop,refresh,privateSummary,readPrivate,unseen:id=>latest.includes(id)&&!seen.has(id)};
    }
    return {row,connect};
})();
