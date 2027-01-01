/* Personal controls and explicit, scoped actions on linked messages. */
const InboxConversation=(()=>{
    function mount({r,log,api,bind,t,esc,dialog,date,error,issue,idle,list,team,$}){
        const base='/threads/'+r.id;
        const pin=$('#ib-pin');
        async function personal(button,action){
            button.disabled=true;
            try{
                await api(base+'/personal','POST',{action,last_id:r.messages.at(-1).id});
                if(!log.isConnected)return;
                if(action==='unread'){
                    idle();
                    team?.refresh(false,true);
                }else{
                    r.pinned=action==='pin';
                    pin.textContent=r.pinned?t('Desfijar','Unpin'):t('Fijar conversación','Pin chat');
                }
                list(1);
            }catch(e){if(log.isConnected)error(e,issue);}
            finally{button.disabled=false;}
        }
        bind('pin',()=>personal(pin,r.pinned?'unpin':'pin'));
        bind('mark-unread',e=>personal(e.currentTarget,'unread'));
        bind('find-text',()=>{
            const modal=dialog(t('Buscar en el chat','Search chat'),
                '<form id="ib-search-chat" class="ib-line"><input type="search" required maxlength="120" autocomplete="off" aria-label="'+
                t('Texto del mensaje','Message text')+'"><button class="ib-primary">'+t('Buscar','Search')+
                '</button></form><div id="ib-results" aria-live="polite"></div>');
            const form=$('#ib-search-chat'),field=form.querySelector('input'),box=$('#ib-results');
            let ticket=0;
            field.focus();
            field.oninput=()=>{ticket++;box.replaceChildren();};
            form.onsubmit=e=>{e.preventDefault();find();};
            async function find(before){
                const term=field.value.trim(),n=++ticket;
                if(!term)return;
                if(!before)box.replaceChildren();
                $('#ib-warning').textContent='';
                try{
                    const result=await api(base+'/search','POST',{term,before});
                    if(!box.isConnected||!modal.open||!log.isConnected||ticket!==n)return;
                    box.querySelector('button')?.remove();
                    if(!result.items.length&&!before)box.textContent=t('Sin coincidencias','No matches');
                    for(const m of result.items){
                        const label=m.direction==='note'?t('Nota interna','Internal note'):
                            m.direction==='incoming'?r.person.name:t('Enviado','Outgoing');
                        const i=m.body.toLowerCase().indexOf(term.toLowerCase());
                        const text=i<0?esc(m.body):esc(m.body.slice(0,i))+'<mark>'+esc(m.body.slice(i,i+term.length))+'</mark>'+esc(m.body.slice(i+term.length));
                        box.insertAdjacentHTML('beforeend','<article><small>'+esc(label)+' · '+esc(date(m.created))+'</small><p dir="auto">'+text+'</p></article>');
                    }
                    if(result.more){
                        const more=document.createElement('button');
                        more.type='button';more.textContent=t('Más resultados','More results');
                        more.onclick=()=>{more.disabled=true;find(result.items.at(-1).id);};
                        box.append(more);
                    }
                }catch(e){
                    if(box.isConnected&&ticket===n){
                        error(e,$('#ib-warning'));
                        const more=box.querySelector('button');
                        if(more)more.disabled=false;
                    }
                }
            }
        });
        if(r.whatsapp?.chat)previews(log,api);
    }

    function previews(log,api){
        if(!window.IntersectionObserver)return;
        const visible=new IntersectionObserver(entries=>{
            for(const {target:b,isIntersecting} of entries){
                if(!isIntersecting||!b.isConnected)continue;
                visible.unobserve(b);
                api('/whatsapp/media/'+encodeURIComponent(b.dataset.file)+'?preview=true','GET',null,null,true)
                    .then(({blob})=>{
                        if(!b.isConnected || !['image/jpeg','image/png'].includes(blob.type))return;
                        const image=new Image(),url=URL.createObjectURL(blob);
                        image.alt='';image.className='ib-thumb';
                        image.onload=image.onerror=()=>{URL.revokeObjectURL(url);if(!image.naturalWidth)image.remove();};
                        image.src=url;
                        b.prepend(image);
                    }).catch(()=>{}); // Keep the explicit open button on a missed preview.
            }
        },{root:log,rootMargin:'120px'});
        function scan(){
            for(const b of log.querySelectorAll('.ib-attachment[data-mime^="image/"]:not([data-thumb])')){
                b.dataset.thumb='true';
                visible.observe(b);
            }
        }
        const observer=new MutationObserver(records=>{
            if(!log.isConnected){observer.disconnect();visible.disconnect();return;}
            if(records.some(row=>row.target===log))scan();
        });
        observer.observe(document.getElementById('tab-inbox'),{childList:true,subtree:true});
        scan();
    }

    function remaining(until,t){
        const minutes=Math.ceil((Date.parse(until)-Date.now())/60000);
        if(!Number.isFinite(minutes))return '';
        return minutes>0?' · '+Math.floor(minutes/60)+' h '+String(minutes%60).padStart(2,'0')+' min':
            t(' · Ventana cerrada',' · Window closed');
    }

    function composer({r,area,log,input,valid,api,dialog,esc,t,report,ready,update}){
        log.classList.add('ib-actionable');
        const clock=document.createElement('span'),banner=document.createElement('div');
        clock.className='ib-window';
        area.closest('.ib-chat').querySelector('.ib-contact small').append(clock);
        banner.className='ib-selected';banner.hidden=true;
        area.prepend(banner);
        let quote=null;
        function set(item){
            quote=item;
            banner.hidden=!quote;
            banner.replaceChildren();
            if(!quote)return;
            banner.innerHTML='<span>'+t('Respuesta a','Reply to')+' · '+esc(item.body)+'</span><button type="button" aria-label="'+
                t('Quitar cita','Remove quote')+'">×</button>';
            banner.querySelector('button').onclick=()=>{set(null);input.focus();};
        }
        function tick(){
            if(!clock.isConnected)return;
            const minutes=Math.ceil((Date.parse(r.whatsapp.until)-Date.now())/60000);
            if(!Number.isFinite(minutes))return;
            clock.classList.toggle('ib-urgent',minutes<=60);
            clock.textContent=remaining(r.whatsapp.until,t);
            clock.title=t('Tiempo para responder','Reply window remaining');
            setTimeout(tick,15000);
        }
        tick();
        log.addEventListener('click',e=>{
            const button=e.target.closest('.ib-context,.ib-retry');
            if(!button||!valid()||!ready())return;
            const article=button.closest('article'), id=Number(article.dataset.message);
            const retry=button.classList.contains('ib-retry');
            const data={last_id:r.messages.at(-1).id,reply_to:r.whatsapp.reply_to,confirm:true};
            if(retry&&id!==data.last_id)return;
            const body=article.querySelector('p').textContent;
            const file=article.querySelector('.ib-attachment')?.dataset.name;
            const title=retry?t('Reintentar envío','Retry send'):t('Responder o reaccionar','Reply or react');
            const modal=dialog(title,'<div id="ib-message-action"><strong>'+esc(r.person.name)+' · '+esc(r.whatsapp.hint)+
                '</strong><blockquote dir="auto">'+esc(body)+(file?' · '+esc(file):'')+'</blockquote></div>');
            const panel=modal.querySelector('#ib-message-action');
            const active=()=>valid()&&modal.open&&panel.isConnected;
            function close(){modal.close();modal.replaceChildren();}
            function add(parent,text,handler,css=''){
                const b=document.createElement('button');
                b.type='button';b.textContent=text;b.className=css;b.onclick=handler;parent.append(b);
                return b;
            }
            let sending=false;
            async function send(){
                if(!active()||!ready()||sending)return;
                sending=true;
                panel.querySelectorAll('button').forEach(b=>b.disabled=true);
                try{
                    const saved=await api('/whatsapp/threads/'+r.id+(retry?'/retry':'/action'),'POST',data);
                    if(active())close();
                    if(area.isConnected)report(['failed','unknown'].includes(saved.state)?InboxReplies.label(saved.state,t,saved.meta_error_code):'');
                }catch(err){
                    if(active())close();
                    if(area.isConnected)report(t('Revisa el historial antes de volver a enviar.','Check history before sending again.'));
                }finally{if(area.isConnected)update();}
            }
            if(retry){
                add(panel,t('Confirmar reintento','Confirm retry'),send,'ib-primary');
                return;
            }
            add(panel,t('Responder con cita','Quote message'),()=>{
                if(!active())return;
                close();set({id,body});input.focus();
            },'ib-choose-quote');
            if(Date.now()-Date.parse(article.querySelector('time').dateTime)>=30*86400000)return;
            const options=document.createElement('div');
            options.className='ib-emojis';panel.append(options);
            for(const emoji of ['👍','❤️','😂','😮','😢','🙏']){
                add(options,emoji,()=>{
                    data.message_id=id;data.emoji=emoji;
                    confirm.hidden=false;
                    confirm.textContent=t('Enviar reacción ','Send reaction ')+emoji;
                });
            }
            const confirm=add(panel,'',send,'ib-primary');
            confirm.hidden=true;
        });
        return {get:()=>quote,set};
    }
    return {mount,composer,previews,remaining};
})();
