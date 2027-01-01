/* Shared team history. Opening another app never inserts a message. */
const Inbox = (() => {
    const root = document.getElementById('tab-inbox');
    const $ = s => root.querySelector(s);
    const t = (es,en) => NuraI18n.currentLang === 'es' ? es : en;
    const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({
        '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
    })[c]);
    const channels = {whatsapp:'WhatsApp',email:'Email',instagram:'Instagram',messenger:'Messenger'};
    const states = () => ({pending:t('Por responder','Needs reply'),open:t('Abiertas','Open'),resolved:t('Resueltas','Resolved')});
    const directions = () => ({note:t('Nota interna','Internal note'),incoming:t('Recibido','Received'),outgoing:t('Enviado fuera de NURA','Sent outside NURA')});
    const options = dict => Object.entries(dict).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join('');
    const date = value => new Date(value).toLocaleString(t('es-MX','en-US'),{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
    const btn = (id,label,css='') => `<button type="button" id="ib-${id}" class="${css}">${esc(label)}</button>`;
    const bind = (id,fn) => { const b=$('#ib-'+id); if(b) b.onclick=fn; };
    const icon = channel => {
        const path = {
            whatsapp:'<path d="M4 17a9 9 0 1 1 4 3l-5 1z"/><path d="M8 7q-1 7 8 10l1-3-3-1-1 1-3-3 1-1-1-3z"/>',
            instagram:'<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17" cy="7" r=".6"/>',
            messenger:'<path d="M6 19a9 9 0 1 1 4 2l-4 1zM6 15l5-6 3 3 4-3-5 6-3-3z"/>',
            email:'<rect x="2" y="5" width="20" height="14" rx="3"/><path d="m3 6 9 7 9-7"/>'
        };
        return `<i class="${channel}" title="${channels[channel]}"><svg width="19" height="19" role="img" aria-label="${channels[channel]}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round">${path[channel]}</svg></i>`;
    };
    function avatar(name,channel){
        const words=String(name||'').trim().split(/\s+/);
        const initials=(words[0][0]||'')+(words.length>1?words.at(-1)[0]:'');
        return `<div class="ib-avatar"><span aria-hidden="true">${esc(initials.toUpperCase())}</span>${icon(channel)}</div>`;
    }
    const drafts=new Map();
    let review, team, session, privateRows=[], onlyPrivate=false;
    let viewer, version=0, listToken=0, paneToken=0, timer, target, patterns, page=1;
    const allowed = () => !!viewer && ['OWNER_ADMIN','OPERATIONS_OFFICER','SALES_AGENT','CREDIT_ADVISOR'].includes(viewer.role);
    const owner = () => viewer?.role==='OWNER_ADMIN';
    const sameSession=()=>viewer===currentUser && session===getCookie('csrf_token');
    function configure(user) {
        // Do not mount a partial Inbox while the shell is switching accounts.
        if(user!==currentUser) user=null;
        Integrations.configure(user);
        const token=getCookie('csrf_token');
        if(viewer!==user || token!==session) drafts.clear();
        session=token;
        viewer=user && hasModule('CORE',user) ? user : null;
        document.getElementById('side-btn-inbox').classList.toggle('module-hidden',!allowed());
        team?.stop();
        team=allowed() && viewer.id && viewer.tenant_id
            ? InboxTeam.connect({viewer,root,$,t,api,dialog,error,list,openThread}) : null;
        target=null;
        navigate(root.classList.contains('active')?'inbox':'');
    }
    async function api(path, method='GET',data,signal,binary=false) {
        const v=version;
        const checkSession=()=>{
            if(v!==version) throw Error('stale');
            if(!sameSession()){
                configure(null);
                throw Error('stale');
            }
        };
        checkSession();
        const url=path.startsWith('/directory?')||path.startsWith('/directory/')?'/api'+path:'/api/inbox'+path;
        const headers={'X-CSRF-Token':session};
        const upload=data?.blob instanceof Blob;
        headers['Content-Type']=upload?'application/octet-stream':'application/json';
        if(upload)headers['X-Inbox-File']=encodeURIComponent(JSON.stringify(data.meta));
        const res=await fetch(url,{method,signal,headers,cache:'no-store',
            body:upload?data.blob:data?JSON.stringify(data):undefined});
        if(!res.ok){
            const error=Error(String(res.status));
            if(upload&&res.status===502){
                const data=await res.json().catch(()=>null);
                checkSession();
                error.meta_error_code=data?.detail?.meta_error_code;
            }
            throw error;
        }
        const json=binary?{blob:await res.blob(),headers:res.headers}:await res.json();
        checkSession();
        return json;
    }
    root.addEventListener('click',event=>{
        const button=event.target.closest('.ib-attachment');
        if(button&&sameSession())InboxMedia.open({root,api,t,mode:'view',source:button.dataset});
    });
    function error(e,box=$('#ib-error')) {
        if(!box || e.message==='stale') return;
        box.textContent=e.message==='409'?t('Conflicto. Actualiza la conversación o revisa el nombre de la plantilla.','Conflict. Refresh the conversation or check the template name.'):
            e.message==='422'?t('Revisa los campos y las variables.','Check fields and variables.'):
            t('No se completó la acción. Revisa la conexión y tus permisos.','Action failed. Check connection and permissions.');
    }
    function contact(p) {
        if(!allowed()) return;
        target={kind:p.kind,id:p.id};
        switchTab('inbox');
    }
    function navigate(tab) {
        if(allowed() && !sameSession()){
            configure(null);
            return;
        }
        team?.clearView();
        InboxReplies.discard();
        review?.stop();
        review=undefined; privateRows=[];onlyPrivate=false;
        Integrations.reset();
        version++; listToken++; paneToken++; clearTimeout(timer);
        root.replaceChildren();
        root.classList.remove('ib-focus');
        patterns=null; page=1;
        const requested=target;
        target=null;
        if(tab!=='inbox'||!allowed()) return;
        root.innerHTML=`<div class="ib-head"><h1>Inbox</h1>${owner()?btn('integrations',t('Integraciones','Integrations')):''}${owner()?btn('manage',t('Plantillas','Templates')):''}
            ${btn('new',t('+ Conversación','+ Conversation'),'ib-primary')}</div>
            <p id="ib-error" role="alert"></p>
            <div class="ib-frame">
            ${owner()?'<button type="button" id="ib-wa-alert" aria-live="polite" hidden></button>':''}
            <aside class="ib-side">
            <div class="ib-line ib-find"><input type="search" id="ib-search" maxlength="120" placeholder="${t('Buscar cliente','Find customer')}" aria-label="${t('Buscar cliente','Find customer')}">
            <button type="button" id="ib-filters" aria-expanded="false" aria-label="${t('Más filtros','More filters')}">
            <svg width="22" height="22" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2.3"/><circle cx="15" cy="17" r="2.3"/></svg></button></div>
            <div class="ib-filters" aria-label="${t('Filtrar chats','Filter chats')}">
            ${btn('all',t('Todos','All'))}${btn('unread',t('No leídos','Unread'))}${btn('waiting',t('Sin responder','Needs reply'))}
            ${owner()?btn('private',t('Sin registrar','Unregistered')):''}${btn('mine',t('Mis chats','Mine'))}</div>
            <div id="ib-more-filters" hidden>${btn('sound',t('Activar sonido','Enable sound'))}<div class="ib-line"><select aria-label="${t('Estado','Status')}" id="ib-state">${options({'':t('Todas','All'),...states()})}</select>
            <select aria-label="${t('Canal','Channel')}" id="ib-channel">${options({'':t('Canales','Channels'),...channels})}</select></div>
            <div class="ib-line"><select id="ib-assignee" aria-label="${t('Responsable','Assignee')}">
                ${options({'':t('Todo el equipo','Whole team'),mine:t('Mis conversaciones','Assigned to me'),unassigned:t('Sin asignar','Unassigned')})}</select>
                </div></div>
            ${owner()?'<button type="button" id="ib-wa-review" hidden></button>':''}
            ${owner()?'<button type="button" id="ib-health" aria-live="polite" hidden></button>':''}
            <div id="ib-list"></div></aside><div id="ib-pane"></div></div><dialog id="ib-dialog"></dialog>`;
        if(owner())$('#ib-private').hidden=true;
        if(owner()) review=InboxWhatsApp.mount({$,t,esc,date,dialog,api,picker,viewer,quick,
            onPrivateSummary:r=>team?.privateSummary(r),
            onPrivateRead:ids=>{team?.readPrivate(ids);drawPrivate();},
            onLive:()=>{
                team?.refresh();
                list();
                $('#ib-wa-actions')?.dispatchEvent(new Event('wa-update'));
            },
            onQueue:items=>{privateRows=items;drawPrivate();},
            linked:id=>{chooseFilter('all');openThread(id);}});
        bind('integrations',Integrations.open);
        bind('health',Integrations.open);
        bind('wa-alert',Integrations.open);
        if(owner())Integrations.watch?.();
        bind('new',picker);
        bind('manage',()=>manage());
        $('#ib-search').oninput=()=>{clearTimeout(timer); listToken++; timer=setTimeout(()=>list(1),250);};
        const chips=$('.ib-filters');
        const setActive=()=>{
            const active=onlyPrivate?'private':$('#ib-unread').getAttribute('aria-pressed')==='true'?'unread':
                $('#ib-state').value==='pending'?'waiting':$('#ib-assignee').value==='mine'?'mine':
                $('#ib-state').value||$('#ib-assignee').value||$('#ib-channel').value?'':'all';
            for(const b of chips.children)b.setAttribute('aria-pressed',String(b.id==='ib-'+active));
        };
        function chooseFilter(key){
            onlyPrivate=key==='private';
            $('#ib-state').value=key==='waiting'?'pending':'';
            $('#ib-assignee').value=key==='mine'?'mine':'';
            $('#ib-channel').value='';
            $('#ib-unread').setAttribute('aria-pressed','false');
            setActive();list(1);
        }
        for(const key of ['all','waiting','mine','private'])bind(key,()=>chooseFilter(key));
        bind('filters',e=>{
            const box=$('#ib-more-filters');
            box.hidden=!box.hidden;
            e.currentTarget.setAttribute('aria-expanded',String(!box.hidden));
        });
        $('#ib-state').onchange=$('#ib-channel').onchange=$('#ib-assignee').onchange=()=>{
            onlyPrivate=false;setActive();list(1);
        };
        setActive();
        bind('unread',e=>{
            const button=e.currentTarget;
            if($('#ib-more-filters').hidden){
                $('#ib-assignee').value=$('#ib-channel').value=$('#ib-state').value='';
            }
            onlyPrivate=false;
            button.setAttribute('aria-pressed',String(button.getAttribute('aria-pressed')!=='true'));
            setActive();list(1);
        });
        team?.enter();
        list(1);
        idle();
        if(requested) choose(requested);
    }
    function idle(){
        team?.clearView();
        paneToken++;
        root.classList.remove('ib-focus');
        $('#ib-pane').dataset.thread=''; highlight();
        $('#ib-pane').innerHTML=`<div class="ib-blank">${icon('email')}<h2>${t('Tu historial de conversaciones','Your conversation history')}</h2>
            <p>${t('Elige un cliente para consultar su historial o registrar un mensaje.','Choose a customer to see their history or log a message.')}</p>
            ${btn('start',t('Elegir cliente','Choose customer'))}</div>`;
        bind('start',picker);
    }
    function highlight(){
        root.querySelectorAll('[data-thread]').forEach(b=>b.setAttribute('aria-current',
            String(b.dataset.thread===$('#ib-pane').dataset.thread)));
    }
    function drawPrivate(){
        const box=$('#ib-list');
        if(!box||!owner())return;
        box.querySelectorAll('[data-private]').forEach(b=>b.remove());
        const term=$('#ib-search').value.trim().replace(/[+ ()-]/g,'');
        const show=page===1 && !document.hidden && sameSession() && !$('#ib-assignee').value &&
            ['','pending'].includes($('#ib-state').value) && ['','whatsapp'].includes($('#ib-channel').value);
        if(show)for(const m of privateRows){
            const unread=team?.unseen(m.id);
            if($('#ib-unread').getAttribute('aria-pressed')==='true'&&!unread)continue;
            if(term&&!m.phone?.includes(term))continue;
            if($('#ib-state').value==='pending'&&m.answered)continue;
            const b=document.createElement('button');
            b.type='button';b.className='ib-item';b.dataset.private=m.id;b.dataset.when=m.updated||m.created;
            b.innerHTML=avatar('?','whatsapp')+'<span><strong>+'+esc(m.phone)+'</strong><span>'+
                esc((m.preview||m.body).slice(0,140))+'</span><small><mark>'+t('Sin registrar','Unregistered')+
                '</mark> · '+date(m.updated||m.created)+'</small></span>';
            if(unread)b.insertAdjacentHTML('beforeend','<b class="ib-unseen">'+t('Nuevo','New')+'</b>');
            b.onclick=()=>review.openPrivate(m.id);
            const next=Array.from(box.children).find(el=>el.dataset.pin!=='true'&&(!el.dataset.when||Date.parse(el.dataset.when)<Date.parse(b.dataset.when)));
            box.insertBefore(b,next||null);
        }
        const empty=box.querySelector('.ib-empty');
        if(empty)empty.hidden=!!box.querySelector('.ib-item');
    }
    async function list(n=page) {
        const token=++listToken, box=$('#ib-list');
        const query=new URLSearchParams({page:n,search:$('#ib-search').value});
        if($('#ib-unread').getAttribute('aria-pressed')==='true') query.set('unread_only','true');
        for(const key of ['state','channel','assignee']) if($('#ib-'+key).value) query.set(key,$('#ib-'+key).value);
        if(onlyPrivate){
            page=1;
            box.innerHTML='<p class="ib-empty">'+t('Sin números pendientes.','No unregistered numbers.')+'</p>';
            drawPrivate();return;
        }
        try{
            const r=await api('/threads?'+query);
            if(token!==listToken) return;
            if(!r.items.length && n>1)return list(n-1);
            team?.sync(r.items);
            page=n;
            box.innerHTML=r.items.map(x=>`<button type="button" class="ib-item" data-pin="${!!x.pinned}" data-when="${esc(x.updated)}" data-thread="${x.id}">
                ${avatar(x.name,x.channel)}<span><strong>${x.pinned?'<span aria-label="'+t('Fijado','Pinned')+'">📌 </span>':''}${esc(x.name)}</strong><span>${esc(x.preview)}</span>
                <small>${x.delivery?InboxReplies.label(x.delivery,t)+' · ':''}${states()[x.state]} · ${date(x.updated)}</small>
                ${InboxTeam.row(x,viewer,t,esc)}</span>${x.unread?`<b class="ib-unseen" aria-label="${x.unread} ${t('sin leer','unread')}">${x.unread}</b>`:''}</button>`).join('')||
                `<p class="ib-empty">${t('Sin conversaciones en esta vista.','No conversations in this view.')}</p>`;
            box.querySelectorAll('[data-thread]').forEach(b=>b.onclick=()=>openThread(Number(b.dataset.thread)));
            drawPrivate();highlight();
            if(n>1) box.insertAdjacentHTML('beforeend',btn('prev',t('Anterior','Previous')));
            if(r.more) box.insertAdjacentHTML('beforeend',btn('next',t('Siguiente','Next')));
            bind('prev',()=>list(n-1)); bind('next',()=>list(n+1));
        }catch(e){if(token===listToken) error(e,box);}
    }
    function dialog(title,content) {
        const d=$('#ib-dialog');
        d.innerHTML=`<div class="ib-line"><h2>${title}</h2>${btn('close',t('Cerrar','Close'))}</div>
            ${content}<p role="alert" id="ib-warning"></p>`;
        bind('close',()=>{d.close();d.replaceChildren();});
        d.oncancel=()=>d.replaceChildren();
        if(!d.open) d.showModal();
        return d;
    }
    function picker(onSelect){
        const review=typeof onSelect==='function';
        const d=dialog(t('Elegir cliente','Choose customer'),`<input id="ib-find" type="search" maxlength="120" aria-label="${t('Buscar','Search')}" placeholder="${t('Nombre, teléfono o correo','Name, phone or email')}"><div id="ib-results"></div>`);
        const input=$('#ib-find'), box=$('#ib-results');
        if(review) {
            const hint=document.createElement('p');
            hint.textContent=t('Busca la ficha correcta. Varias personas pueden compartir teléfono.',
                'Find the right contact. Several people may share a phone.');
            input.before(hint);
        }
        input.focus();
        let seq=0;
        input.oninput=()=>{
            clearTimeout(timer);
            const i=++seq;
            box.replaceChildren();
            if(!input.value.trim()) return;
            timer=setTimeout(async()=>{
                try{
                    if(!box.isConnected||!d.open)return;
                    const r=await api('/directory?'+(review?'active_only=true&':'')+'search='+encodeURIComponent(input.value.trim()));
                    if(seq!==i||!box.isConnected) return;
                    box.innerHTML=r.items.map((p,j)=>btn('pick'+j,[p.name,p.code,p.phone,review&&p.shared_phone?t('Teléfono compartido','Shared phone'):''].filter(Boolean).join(' · '))).join('')||t('Sin resultados','No matches');
                    r.items.forEach((p,j)=>bind('pick'+j,()=>{
                        if(review) onSelect(p);
                        else {d.close();choose(p);}
                    }));
                }catch(e){error(e,box);}
            },220);
        };
    }
    async function choose(p){
        const i=paneToken;
        try{
            const r=await api('/contacts/'+p.kind+'/'+p.id);
            if(i!==paneToken) return;
            const d=dialog(esc(r.person.name),`<p>${t('Historial por canal','Channel history')}</p>`+
                r.threads.map((x,j)=>btn('old'+j,channels[x.channel]+' · '+date(x.updated))).join('')+
                `<p>${t('Iniciar o continuar','Start or continue')}</p>`+Object.keys(channels).map(c=>btn('via'+c,channels[c])).join(''));
            r.threads.forEach((x,j)=>bind('old'+j,()=>{d.close();openThread(x.id);}));
            Object.keys(channels).forEach(c=>bind('via'+c,()=>{
                d.close();
                const old=r.threads.find(x=>x.channel===c);
                openThread(old?.id,{person:r.person,channel:c,messages:[]});
            }));
        }catch(e){if(i===paneToken) error(e);}
    }
    async function openThread(id,empty) {
        const i=++paneToken;
        $('#ib-error').textContent='';
        try{
            const [r,library]=await Promise.all([id?api('/threads/'+id):empty,api('/templates')]);
            if(i!==paneToken) return;
            patterns=library;
            render(r);
        }catch(e){if(i===paneToken) error(e);}
    }
    function bubble(m){
        const prefix=m.template?t('WhatsApp · Recordatorio · ','WhatsApp · Reminder · '):'WhatsApp · ';
        const label=m.delivery?prefix+InboxReplies.label(m.delivery,t,m.meta_error_code):
            m.auto_linked?t('WhatsApp · Vínculo guardado','WhatsApp · Saved link'):
            m.source==='whatsapp_cloud'?t('WhatsApp · Vinculó','WhatsApp · Linked by'):directions()[m.direction];
        const info=label+(!m.auto_linked&&m.author?' · '+m.author:'');
        const time=new Date(m.created).toLocaleTimeString(t('es-MX','en-US'),{hour:'numeric',minute:'2-digit'});
        const inbound=m.direction==='incoming' && m.source==='whatsapp_cloud';
        const compact=m.delivery&&!m.template;
        const ticks={sent:'✓ ',delivered:'✓✓ ',read:'✓✓ '};
        const status=compact?(ticks[m.delivery]||'')+InboxReplies.label(m.delivery,t,m.meta_error_code):info;
        return `<article class="${m.direction}" data-message="${m.id}" title="${esc(info)}">
            ${m.quote?'<blockquote dir="auto">'+esc(m.quote)+'</blockquote>':''}
            <p dir="auto">${m.reaction?t('Reacción · ','Reaction · '):''}${esc(m.body)}</p>${InboxMedia.link(m.media,t,esc)}
            ${m.peer_reaction?'<span class="ib-peer">'+esc(m.peer_reaction)+'</span>':''}
            ${m.retried?'<small>'+t('Reintento manual','Manual retry')+'</small>':''}
            ${m.retryable?'<button type="button" class="ib-retry">'+t('Reintentar','Retry')+'</button>':''}
            ${inbound?'<button class="ib-context" type="button" aria-label="'+t('Responder o reaccionar','Reply or react')+'">↩</button>':''}
            <small><span class="${inbound?'ib-sr':''}">${esc(status)}</span>
            <time datetime="${esc(m.created)}">${esc(time)}</time></small></article>`;
    }
    function transcript(messages,prior){
        let previous=prior && new Date(prior.created).toLocaleDateString(t('es-MX','en-US'),{day:'numeric',month:'short',year:'numeric'});
        return messages.map(m=>{
            const day=new Date(m.created).toLocaleDateString(t('es-MX','en-US'),{day:'numeric',month:'short',year:'numeric'});
            const divider=day===previous?'':`<div class="ib-day">${esc(day)}</div>`;
            previous=day;
            return divider+bubble(m);
        }).join('');
    }
    async function profile(person){
        const d=dialog(t('Ficha del cliente','Customer profile'),`<div class="ib-info">
            <strong>${esc(person.name)}</strong><p>${esc(person.phone)} ${esc(person.email)}</p>
            <div id="ib-facts" aria-live="polite">${t('Cargando…','Loading…')}</div></div>
            ${btn('full',t('Abrir ficha completa','Open full profile'),'ib-primary')}`);
        const box=$('#ib-facts');
        bind('full',()=>{d.close();Directory.open(person.kind,person.id);});
        try{
            const p=await api('/directory/'+person.kind+'/'+person.id);
            if(!d.open||!box.isConnected)return;
            if(p.kind!==person.kind||p.id!==person.id)throw Error('409');
            const when=x=>new Date(x).toLocaleString(t('es-MX','en-US'),{dateStyle:'medium',timeStyle:'short',timeZone:viewer.crm_timezone||undefined});
            const money=n=>(n/100).toLocaleString(t('es-MX','en-US'),{style:'currency',currency:'MXN'})+' MXN';
            const row=(name,value)=>`<div><small>${name}</small><strong>${esc(value)}</strong></div>`;
            const meetings=[p.meeting,...p.activity.filter(a=>(a.follow_type||a.type)==='MEETING').map(a=>a.follow)]
                .filter(at=>at&&Date.parse(at)>Date.now()).sort((a,b)=>Date.parse(a)-Date.parse(b));
            const quotes=p.quotes?.filter(q=>['quoted','follow_up'].includes(q.status));
            const notes=p.activity.filter(a=>a.type==='NOTE');
            box.innerHTML=row(t('Próxima cita','Next appointment'),meetings.length?when(meetings[0]):t('Sin programar','Not scheduled'))+
                (quotes?row(t('Cotizaciones abiertas','Open quotes'),quotes.length)+quotes.slice(0,3).map(q=>row(esc(q.code),money(q.cents))).join(''):'')+
                (p.sales?row(t('Saldo pendiente','Outstanding balance'),money(p.sales.reduce((s,x)=>s+x.balance,0)))+
                    row(t('Compras','Purchases'),p.sales.length)+p.sales.slice(0,3).map(x=>row(esc(x.number)+' · '+when(x.at),money(x.total))).join(''):'')+
                notes.slice(0,3).map(a=>row(t('Nota · ','Note · ')+when(a.at),a.text)).join('');
        }catch(e){if(box.isConnected)error(e,box);}
    }
    function render(r){
        const p=r.person,c=r.channel, commerce=hasModule('COMMERCE',viewer);
        const available=p.kind==='customer'?p.state==='ACTIVE':!['LOST','CONVERTED'].includes(p.state);
        const library=()=>patterns.items.filter(x=>['email','whatsapp'].includes(c)&&(x.channel==='both'||x.channel===c));
        const connected=c==='whatsapp' && (r.whatsapp || r.remembered || r.messages.some(m=>m.source==='whatsapp_cloud'));
        const remembered=owner()&&r.remembered;
        root.classList.add('ib-focus');
        $('#ib-pane').dataset.thread=r.id||'';
        highlight();
        $('#ib-pane').innerHTML=`<div class="ib-chat"><div class="ib-line ib-bar">
            <button type="button" id="ib-back" aria-label="${t('Volver al Inbox','Back to Inbox')}">‹</button>
            <button id="ib-contact" type="button" aria-label="${t('Ver ficha de ','View profile of ')+esc(p.name)}">
            ${avatar(p.name,c)}
            <span class="ib-contact"><strong title="${esc(p.name)}">${esc(p.name)}</strong>
            <small>${channels[c]}${r.whatsapp?.chat?' · '+esc(r.whatsapp.hint):remembered?t(' vinculado',' linked'):''}</small></span></button>
            <details class="ib-more">
            <summary aria-label="${t('Opciones de conversación','Chat options')}">•••</summary>
            <div id="ib-wa-menu">
            ${r.id?btn('find-text',t('Buscar en el chat','Search chat'))+btn('pin',r.pinned?t('Desfijar','Unpin'):t('Fijar conversación','Pin chat'))+
                btn('mark-unread',t('Marcar como no leído','Mark unread')):''}
            ${r.id&&team?'<div id="ib-team" class="ib-line"></div>':''}
            ${r.id?btn('toggle',r.state==='resolved'?t('Reabrir','Reopen'):t('Resolver','Resolve')):''}
            ${remembered?btn('wa-forget',t('Dejar de recordar','Forget link')):''}</div></details></div>
            <div class="ib-log" role="log" aria-label="${t('Mensajes','Messages')}">${r.more?btn('older',t('Ver anteriores','Load earlier')):''}${transcript(r.messages)}</div>
            <div id="ib-wa-actions" hidden></div>
            ${connected?`<details class="ib-manual"><summary>${t('Nota interna o registro manual','Internal note or manual log')}</summary>`:''}
            <div class="ib-compose"><div class="ib-line">
            <select aria-label="${t('Tipo de registro','Log type')}" id="ib-direction">${options(directions())}</select>
            ${['email','whatsapp'].includes(c)?btn('insert',t('Plantilla','Template')):''}</div>
            <textarea id="ib-body" maxlength="3000" rows="2" aria-label="${t('Mensaje','Message')}" placeholder="${t('Escribe aquí…','Write here…')}"></textarea>
            <div class="ib-line"><small>${t('Registro manual. Guardar no envía mensajes.','Manual log. Saving does not send messages.')}</small>
            <a id="ib-external" target="_blank" rel="noopener noreferrer" hidden></a>${btn('save',t('Guardar','Save'),'ib-primary')}</div>
            </div>${connected?'</details>':''}
            <div role="alert" id="ib-issue"></div></div>
            <dialog class="ib-person" id="ib-tools" aria-labelledby="ib-tools-title">
                <div class="ib-line"><h2 id="ib-tools-title">${t('Acciones','Actions')}</h2>${btn('dismiss',t('Cerrar','Close'))}</div>
                <p>${esc(p.name)}</p>
                <div class="ib-grid">
                ${r.whatsapp?.chat&&!r.whatsapp.reason?
                    tile('file',t('Adjuntar','Attach'),'M20 11 11 20a6 6 0 0 1-8-8L13 2a4 4 0 0 1 6 6l-9 9a2 2 0 0 1-3-3l8-8')+
                    tile('voice',t('Nota de voz','Voice note'),'M9 5a3 3 0 1 1 6 0v7a3 3 0 0 1-6 0zM5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8')+
                    (commerce?tile('quotes',t('Enviar PDF','Send PDF'),'M5 3h10l4 4v14H5zM14 3v5h5M8 13h8m-8 4h6'):''):''}
                ${available?tile('book',t('Agendar','Schedule'),'M4 5h16v15H4zM8 3v4m8-4v4M4 10h16m-8 2v6m-3-3h6'):''}
                ${available&&commerce&&viewer.role!=='OPERATIONS_OFFICER'?tile('quote',t('Cotizar','Quote'),'M5 3h10l4 4v14H5zM14 3v5h5M8 12h8m-8 4h5'):''}
                ${available&&commerce&&NuraSales.canCollect()?tile('sale',t('Venta','Sale'),'M3 7h18v13H3zM8 9V6a4 4 0 0 1 8 0v3M9 14l2 2 4-4'):''}
                ${r.whatsapp?.chat&&!r.whatsapp.reason?tile('quick',t('Respuestas rápidas','Quick replies'),'M4 4h16v12H9l-5 4zM8 8h8M8 12h5'):''}
                ${tile('note',t('Nota interna','Internal note'),'M14 4H4v16h16V10M10 14l1-4 7-7 3 3-7 7z')}
                ${available?tile('follow',t('Seguimiento','Follow-up'),'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l4 2'):''}
                ${tile('profile',t('Perfil','Profile'),'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21a8 7 0 0 1 16 0')}
                </div></dialog>`;
        function tile(id,label,path){
            return `<button id="ib-${id}" type="button"><span><svg width="23" height="23" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg></span>${label}</button>`;
        }
        const tools=$('#ib-tools'),menu=$('.ib-more');
        const launch=(id,fn)=>bind(id,()=>{tools.close();menu.open=false;fn();});
        launch('dismiss',()=>{});
        launch('profile',()=>profile(p));
        bind('contact',()=>{menu.open=false;profile(p);});
        launch('book',()=>openCalendarScheduleModal(null,p.kind,{directoryContact:p}));
        launch('follow',()=>openCalendarScheduleModal(null,p.kind,{directoryContact:p,followCall:true}));
        launch('quote',()=>openCommerceQuoteModal(p.kind,p.id));
        launch('sale',()=>NuraSales.direct(p));
        launch('note',()=>{
            if(manual)manual.open=true;
            if(!body.value.trim())dir.value='note';
            draft();body.focus();
        });
        tools.onclick=e=>{if(e.target===tools)tools.close();};
        menu.addEventListener('click',e=>{if(e.target.closest('button'))menu.open=false;});
        bind('back',idle);
        bind('wa-forget',()=>{
            $('.ib-more').open=false;
            const d=dialog(t('Dejar de recordar','Forget link'),`
                <p>${t('Los próximos mensajes volverán a «Por vincular». El historial del chat se conserva.',
                    'New messages will return to the review queue. Chat history is preserved.')}</p>
                ${btn('wa-forget-confirm',t('Confirmar','Confirm'),'ib-primary')}`);
            bind('wa-forget-confirm',async e=>{
                const button=e.currentTarget;
                button.disabled=true;
                try{
                    await api('/whatsapp/threads/'+r.id+'/forget','POST',{confirm:true,source_key:r.remembered});
                    if(!button.isConnected||!d.open)return;
                    d.close();
                    d.replaceChildren();
                    openThread(r.id);
                }catch(err){if(button.isConnected)error(err,$('#ib-warning'));}
            });
        });
        const log=$('.ib-log'),issue=$('#ib-issue'),body=$('#ib-body'),dir=$('#ib-direction');
        const reload=()=>{list();openThread(r.id);};
        function syncChat(next,afterSend){
            const last=r.messages.at(-1);
            if(!next.messages.some(m=>m.id===last.id)){reload();return;}
            const follow=afterSend || log.scrollHeight-log.clientHeight-log.scrollTop<70;
            const fresh=next.messages.filter(m=>m.id>last.id);
            const receipts=next.messages.filter(m=>m.id<=last.id && m.delivery &&
                r.messages.some(old=>old.id===m.id && (old.delivery!==m.delivery || old.peer_reaction!==m.peer_reaction || old.retryable!==m.retryable)));
            for(const m of receipts){
                const old=log.querySelector('[data-message="'+m.id+'"]');
                if(old)old.outerHTML=bubble(m);
            }
            if(fresh.length) log.insertAdjacentHTML('beforeend',transcript(fresh,last));
            const changed=fresh.length||receipts.length||next.revision!==r.revision||next.state!==r.state;
            Object.assign(r,next);
            if(changed){
                if(follow)log.scrollTop=log.scrollHeight;
                const bar=$('#ib-team');
                if(bar){bar.replaceChildren();team.show(r);}
                list();
            }
        }
        if(r.id)InboxConversation.mount({r,log,api,bind,t,esc,dialog,date,error,issue,idle,list,team,$});
        const reviewPending=()=>review?.openPrivate(r.whatsapp.review_id,{...p,remembered});
        InboxReplies.mount({r,$,t,esc,date,dialog,api,viewer,drafts,reload,syncChat,reviewPending});
        const chatInput=$('#ib-wa-actions .ib-wa-chat textarea');
        if(chatInput)for(const mode of ['file','voice','quotes']){
            launch(mode,()=>InboxMedia.open({root,api,t,mode,recipient:p.name+' · '+r.whatsapp.hint,
                base:'/whatsapp/threads/'+r.id,snapshot:{reply_to:r.whatsapp.reply_to,last_id:r.messages.at(-1).id},
                done:()=>{if(chatInput.isConnected)$('#ib-wa-actions').dispatchEvent(new Event('wa-update'));}}));
        }
        if(chatInput)launch('quick',quick(chatInput,p.name));
        const plus=document.createElement('button');
        plus.type='button';plus.id='ib-plus';plus.innerHTML='<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 4v16M4 12h16"/></svg>';
        plus.setAttribute('aria-label',t('Acciones del cliente','Customer actions'));
        plus.onclick=()=>{menu.open=false;tools.showModal();};
        ($('#ib-wa-actions .ib-wa-chat')||(connected?$('#ib-wa-actions'):$('.ib-compose .ib-line'))).prepend(plus);
        log.addEventListener('pointerdown',()=>menu.open=false);
        log.scrollTop=log.scrollHeight;
        team?.show(r);
        let oldest=r.messages[0]?.id;
        bind('older',async e=>{
            const b=e.currentTarget;
            b.disabled=true;
            try{
                const prev=await api('/threads/'+r.id+'?before='+oldest);
                const old=log.scrollHeight;
                const nextDay=b.nextElementSibling;
                b.insertAdjacentHTML('afterend',transcript(prev.messages));
                const days=log.querySelectorAll('.ib-day');
                const prior=days[Array.from(days).indexOf(nextDay)-1];
                if(prior && nextDay && prior.textContent===nextDay.textContent)nextDay.remove();
                oldest=prev.messages[0]?.id;
                if(!prev.more) b.remove();
                log.scrollTop=log.scrollHeight-old;
            }catch(err){error(err,issue);}finally{b.disabled=false;}
        });
        const link=$('#ib-external');
        const draftKey=[p.kind,p.id,c,r.id||0].join('/');
        function draft(){
            if(body.value) drafts.set(draftKey,{text:body.value,mode:dir.value});
            else drafts.delete(draftKey);
            link.hidden=true;
            link.removeAttribute('href');
            if(connected||dir.value!=='outgoing'||!body.value.trim()||r.pause_external||r.whatsapp?.reason==='blocked') return;
            const text=encodeURIComponent(body.value);
            const digits=String(p.phone||'').replace(/\D/g,'');
            if(c==='whatsapp'&&/^\d{10,15}$/.test(digits)){
                link.href='https://wa.me/'+(digits.length===10&&!p.phone.startsWith('+')?'52':'')+digits+'?text='+text;
            }else if(c==='email'&&/^[^@\s?&#%]+@[^@\s?&#%]+$/.test(p.email||'')){
                link.href='mailto:'+encodeURIComponent(p.email)+'?body='+text;
            }else return;
            link.textContent=t('Abrir ','Open ')+channels[c]+' ↗';
            link.hidden=false;
        }
        body.oninput=dir.onchange=draft;
        const savedDraft=drafts.get(draftKey);
        if(savedDraft){body.value=savedDraft.text;dir.value=savedDraft.mode;draft();}
        const manual=$('.ib-manual');
        if(manual){
            manual.open=false;
            manual.ontoggle=()=>{if(manual.open)body.focus();};
        }
        bind('insert',()=>{
            if(library().length) insert(library(),p,body,dir,draft);
            else if(owner()) manage();
            else issue.textContent=t('Aún no hay plantillas para este canal.','No templates for this channel yet.');
        });
        let retry;
        const pane=$('.ib-chat');
        async function commit(button,path,method,data){
            if(!pane.isConnected) return;
            if(pane.dataset.busy) return;
            pane.dataset.busy='1';
            button.disabled=body.disabled=dir.disabled=true;
            try{
                const saved=await api(path,method,data);
                if(!pane.isConnected) return;
                if(method==='POST') {body.value='';retry=null;draft();}
                list(); await openThread(saved.id);
            }catch(e){error(e,issue);}finally{delete pane.dataset.busy;button.disabled=body.disabled=dir.disabled=false;}
        }
        bind('toggle',e=>commit(e.currentTarget,'/threads/'+r.id,'PATCH',
            {state:r.state==='resolved'?'open':'resolved',last_id:r.messages.at(-1).id}));
        bind('save',e=>{
            if(!body.value.trim()){body.focus();return;}
            if(dir.value==='outgoing'&&!confirm(t('¿Ya enviaste este mensaje fuera de NURA?','Did you already send this outside NURA?'))) return;
            if(!retry||retry.body!==body.value||retry.direction!==dir.value)
                retry={thread_id:r.id, request_key:crypto.randomUUID(),kind:p.kind,contact_id:p.id,channel:c,direction:dir.value,body:body.value};
            commit(e.currentTarget,'/messages','POST',retry);
        });
    }
    const variables=()=>({cliente:t('Cliente','Customer'),negocio:t('Negocio','Business'),servicio:t('Servicio','Service'),fecha:t('Fecha','Date'),hora:t('Hora','Time')});
    // A separate dialog keeps the private transcript and its reply target mounted.
    function quick(input,name=''){
        const active=()=>sameSession()&&input.isConnected&&!input.disabled;
        async function open(){
            if(!active()||$('#ib-quick-dialog'))return;
            const panel=document.createElement('dialog');
            panel.id='ib-quick-dialog';
            panel.setAttribute('aria-label',t('Respuestas rápidas','Quick replies'));
            panel.innerHTML='<div class="ib-line"><h2>'+t('Respuestas rápidas','Quick replies')+
                '</h2>'+btn('quick-close',t('Cerrar','Close'))+'</div><p role="status">'+t('Cargando…','Loading…')+'</p>';
            root.append(panel);
            panel.onclose=()=>{panel.remove();if(active())input.focus();};
            bind('quick-close',()=>panel.close());
            panel.showModal();
            const status=panel.querySelector('p');
            try{
                const library=await api('/templates');
                if(!active()||!panel.open){panel.close();return;}
                const items=library.items.filter(x=>['whatsapp','both'].includes(x.channel));
                if(!items.length){
                    status.textContent=t('No hay respuestas guardadas. El propietario puede crearlas en Inbox → Plantillas.',
                        'No saved replies. The owner can create them in Inbox → Templates.');
                    return;
                }
                status.textContent=t('Revisa el borrador antes de enviarlo.','Review the draft before sending.');
                insert(items,{name},input,null,()=>input.dispatchEvent(new Event('input')),panel,library.business);
            }catch{
                status.textContent=t('No se pudieron cargar las plantillas.','Could not load templates.');
            }
        }
        input.addEventListener('input',e=>{
            if(input.value!=='/'||e.isComposing||!active()||!e.isTrusted)return;
            input.value='';
            input.dispatchEvent(new Event('input'));
            open();
        });
        return open;
    }
    function insert(items,p,body,dir,draft,panel,business=patterns?.business){
        const html=`<select id="ib-pattern" aria-label="Template">${options(Object.fromEntries(items.map((x,i)=>[i,x.name])))}</select>
            <form id="ib-fields"></form>`;
        if(panel)panel.insertAdjacentHTML('beforeend',html+'<p role="alert"></p>');
        const d=panel||dialog(t('Usar plantilla','Use template'),html);
        const warning=panel?panel.querySelector('[role=alert]'):$('#ib-warning');
        const form=$('#ib-fields'), pick=$('#ib-pattern');
        pick.onchange=()=>{
            const template=items[pick.value].body;
            const auto={cliente:p.name,negocio:business};
            form.innerHTML=Object.entries(variables()).filter(([k])=>template.includes('{{'+k+'}}')).map(([k,label])=>
                `<label>${label}<input required maxlength="180" name="${k}" value="${esc(auto[k])}"></label>`).join('')+
                `<p class="ib-preview"></p><button class="ib-primary">${t('Usar borrador','Use draft')}</button>`;
            const preview=form.querySelector('.ib-preview');
            form.oninput=()=>{
                const fields=new FormData(form);
                preview.textContent=template.replace(/{{(\w+)}}/g,(tag,k)=>fields.get(k)?.trim()||tag);
            };
            form.oninput();
            form.onsubmit=e=>{
                e.preventDefault();
                if(preview.textContent.length>3000||/{{\w+}}/.test(preview.textContent)){
                    warning.textContent=t('Revisa las variables y la longitud.','Check fields and length.');return;
                }
                if(!sameSession()||!body.isConnected||body.disabled){d.close();return;}
                if(body.value.trim()&&!confirm(t('¿Reemplazar el borrador?','Replace draft?')))return;
                body.value=preview.textContent;if(dir)dir.value='outgoing';draft();d.close();body.focus();
            };
        };
        pick.onchange();
    }
    async function manage(){
        const v=version;
        try{
            patterns=await api('/templates');
            const d=dialog(t('Plantillas del negocio','Business templates'),
                `<select id="ib-edit" aria-label="Template">${options({'':t('+ Nueva plantilla','+ New template')})}${patterns.items.map(x=>`<option value="${x.id}">${esc(x.name)} · ${esc(x.channel)}</option>`).join('')}</select>
                <form id="ib-form">
                <label>${t('Nombre','Name')}<input id="ib-name" maxlength="80" required></label>
                <label>${t('Canal','Channel')}<select id="ib-type">${options({both:t('WhatsApp y correo','WhatsApp and email'),whatsapp:'WhatsApp',email:'Email'})}</select></label>
                <label>${t('Mensaje','Message')}<textarea id="ib-text" maxlength="3000" rows="5" required></textarea></label>
                <div>${Object.entries(variables()).map(([k,label])=>btn('var-'+k,'+ '+label)).join('')}</div>
                <div class="ib-line"><button class="ib-primary">${t('Guardar','Save')}</button>${btn('delete',t('Eliminar','Delete'))}</div>
                </form>`);
            const select=$('#ib-edit'), body=$('#ib-text'), name=$('#ib-name'), type=$('#ib-type'),form=$('#ib-form');
            for(const k of Object.keys(variables())) bind('var-'+k,()=>{
                body.setRangeText('{{'+k+'}}',body.selectionStart,body.selectionEnd,'end');body.focus();
            });
            select.onchange=()=>{
                const x=patterns.items.find(x=>x.id===Number(select.value));
                name.value=x?.name||'';body.value=x?.body||'';type.value=x?.channel||'both';
                $('#ib-delete').hidden=!x;
            };
            select.onchange();
            async function change(remove){
                if(remove&&!confirm(t('¿Eliminar plantilla?','Delete template?')))return;
                const warning=$('#ib-warning');
                const id=select.value;
                if(form.dataset.busy)return;
                form.dataset.busy='1';
                try{
                    await api('/templates'+(id?'/'+id:''),remove?'DELETE':id?'PUT':'POST',
                        remove?undefined:{name:name.value,channel:type.value,body:body.value});
                    if(v!==version||!form.isConnected)return;
                    d.close();
                    patterns=await api('/templates');
                    $('#ib-error').textContent=t('Plantillas actualizadas.','Templates updated.');
                }catch(e){error(e,warning);}finally{delete form.dataset.busy;}
            }
            form.onsubmit=e=>{e.preventDefault();change(false);};
            bind('delete',()=>change(true));
        }catch(e){error(e);}
    }
    document.addEventListener('visibilitychange',()=>{
        if(document.hidden)$('#ib-quick-dialog')?.close();
        if(!document.hidden && allowed() && !sameSession()) configure(null);
    });
    return {configure,allowed,navigate,contact};
})();
