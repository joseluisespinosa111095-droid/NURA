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
        function reset() {
            badge.textContent='';
            badge.hidden=true;
            badge.removeAttribute('aria-label');
        }
        function tick() {
            clearTimeout(timer);
            if(valid() && !document.hidden) timer=setTimeout(()=>refresh(true),25000);
        }
        async function refresh(periodic=false) {
            clearTimeout(timer);
            const seq=++ticket;
            if(!valid()){reset();return;}
            if(document.hidden)return;
            const view=current(focused)?focused:null;
            try {
                const result=await api('/summary'+(view?'?thread_id='+view.item.id:''));
                if(seq!==ticket || !valid() || document.hidden)return;
                if(result.user_id!==viewer.id || result.tenant_id!==viewer.tenant_id){reset();return;}
                badge.hidden=!result.unread;
                badge.textContent=result.unread ? String(result.unread) : '';
                badge.setAttribute('aria-label',result.unread+t(' sin leer',' unread'));
                const arrived=previous && (result.unread>previous.unread || result.latest>(previous.latest||0));
                previous=result;
                if(arrived) NuraUI.toast(t('Tienes mensajes nuevos en Inbox.','New messages in Inbox.'));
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
            } finally {view.busy=false;}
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
            ticket++;
            clearTimeout(timer);
            document.removeEventListener('visibilitychange',visible);
            reset();
        }
        return {enter,show,sync,clearView,stop,refresh};
    }
    return {row,connect};
})();
