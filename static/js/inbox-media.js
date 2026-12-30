/* Attachments live only in this dialog. No third-party viewers, persistent drafts or auto-send. */
const InboxMedia = (() => {
    const limit=16*1024*1024;
    const accept='.jpg,.jpeg,.png,.heic,.heif,.webp,.mp4,.mov,.3gp,.m4a,.aac,.amr,.mp3,.wav,.ogg,.webm,.pdf,.doc,.docx,.xls,.xlsx';
    function link(file,t,esc){
        if(!file)return '';
        return '<button type="button" class="ib-attachment" data-file="'+esc(file.id)+'" data-mime="'+
            esc(file.mime)+'" data-name="'+esc(file.name)+'">'+t('Ver','View')+' · '+esc(file.name)+'</button>';
    }
    function open({root,api,t,mode,base,recipient,snapshot,done,source}){
        if(root.querySelector('#ib-media'))return;
        const panel=document.createElement('dialog');
        panel.id='ib-media';
        root.append(panel);
        function el(tag,text,parent=panel){
            const node=document.createElement(tag);
            if(text)node.textContent=text;
            parent.append(node);
            return node;
        }
        const header=el('div');
        header.className='ib-line';
        const title=el('strong',({file:t('Adjuntar archivo','Attach file'),voice:t('Nota de voz','Voice note'),
            quotes:t('Enviar cotización','Send quote'),view:source?.name})[mode],header);
        const cancel=el('button',t('Cerrar','Close'),header);
        if(recipient)el('p',t('WhatsApp para ','WhatsApp to ')+recipient);
        const controls=el('div'),preview=el('div'),status=el('p'),send=el('button',t('Enviar por WhatsApp','Send via WhatsApp'));
        status.setAttribute('role','status');
        send.className='ib-primary';send.id='ib-media-send';send.hidden=true;
        let url,stream,recorder,timer,file,quote,busy=false,ticket=0,disposed=false;
        const active=()=>panel.open&&panel.isConnected&&!disposed;
        function release(){
            clearInterval(timer);
            if(recorder?.state==='recording')recorder.stop();
            stream?.getTracks().forEach(track=>track.stop());
        }
        function cleanup(){
            if(disposed)return;
            disposed=true;release();
            if(url)URL.revokeObjectURL(url);
            panel.remove();
            window.removeEventListener('pagehide',close);
            document.removeEventListener('visibilitychange',hide);
            observer.disconnect();
        }
        const observer=new MutationObserver(()=>{if(!panel.isConnected)cleanup();});
        observer.observe(root,{childList:true});
        function close(){panel.close();cleanup();}
        function hide(){if(document.hidden&&mode==='voice'&&!file)close();}
        cancel.onclick=close;
        panel.onclose=cleanup;
        panel.oncancel=e=>{if(busy)e.preventDefault();};
        document.addEventListener('visibilitychange',hide);
        window.addEventListener('pagehide',close);
        panel.showModal();
        function reset(){
            if(url)URL.revokeObjectURL(url);
            preview.replaceChildren();send.hidden=true;file=quote=null;status.textContent='';
        }
        function report(err){
            if(err.meta_error_code){
                status.textContent=t('No se subió el archivo. ','File upload failed. ')+InboxReplies.label('failed',t,err.meta_error_code);
                return;
            }
            const msg=String(err.message);
            status.textContent=({
                '409':t('Cambió la conversación o la cotización. Vuelve a abrirla.','Chat or quote changed. Open it again.'),
                '413':t('El archivo supera el límite.','File exceeds the limit.'),
                '422':t('Formato no compatible o archivo dañado.','Unsupported or damaged file.'),
                '403':t('Acceso no disponible.','Access unavailable.'),
                '502':t('No se pudo transferir el archivo a través de Meta.','Media transfer with Meta failed.')
            })[msg]|| (busy?t('Sin confirmar. Revisa el historial antes de volver a enviar.','Unconfirmed. Check history before sending again.'):
                t('No se pudo abrir. Intenta de nuevo.','Unable to open. Try again.'));
        }
        function show(blob,name,download=false){
            url=URL.createObjectURL(blob);
            const mime=blob.type.split(';')[0];
            const kind=mime.startsWith('image/')?'img':mime.startsWith('video/')?'video':
                mime.startsWith('audio/')?'audio':mime==='application/pdf'||/\.pdf$/i.test(name)?'iframe':'';
            el('p',name+' · '+Math.ceil(blob.size/1024)+' KB',preview);
            if(kind){
                const player=el(kind,'',preview);
                if(kind==='audio'||kind==='video'){player.controls=true;player.playsInline=true;}
                if(kind==='iframe')player.title=name;
                if(kind==='img')player.alt=name;
                // Decoding may finish after the send. Never overwrite delivery information.
                player.onerror=()=>{
                    if(!preview.contains(player))return;
                    player.replaceWith(document.createTextNode(t('Sin vista previa en este dispositivo.','No preview on this device.')));
                };
                player.src=url;
            }
            if(download){
                const a=el('a',t('Descargar','Download'),preview);
                a.download=name;a.href=url;
            }
        }
        function choose(blob){
            reset();
            if(!blob.size || blob.size>limit){report(Error('413'));return;}
            file=blob;show(file,file.name);send.hidden=false;
        }
        async function view(){
            status.textContent=t('Abriendo…','Opening…');
            const path='/whatsapp/media/'+encodeURIComponent(source.file);
            const office=/\.(docx?|xlsx?)$/i.test(source.name);
            const compat=source.mime==='audio/ogg'&&!document.createElement('audio').canPlayType('audio/ogg; codecs=opus');
            try{
                const res=await api(path+(office||compat?'?preview=true':''),'GET',null,null,true);
                if(!active())return;
                status.textContent='';
                if(office){
                    el('pre',(await res.blob.text())||t('Sin texto para mostrar','No text available'),preview);
                    const get=el('button',t('Preparar descarga','Prepare download'),preview);
                    get.onclick=async()=>{
                        get.disabled=true;
                        try{
                            const original=await api(path,'GET',null,null,true);
                            if(active()){get.remove();show(original.blob,source.name,true);}
                        }catch(e){get.disabled=false;report(e);}
                    };
                }else show(res.blob,compat?source.name.replace(/\.ogg$/i,'.m4a'):source.name,true);
            }catch(e){report(e);}
        }
        async function record(){
            const stop=el('button',t('Detener','Stop'),controls);
            stop.disabled=true;
            try{
                const mimeType=['audio/mp4','audio/webm;codecs=opus','audio/ogg;codecs=opus']
                    .find(type=>MediaRecorder.isTypeSupported(type));
                if(!mimeType)throw Error();
                stream=await navigator.mediaDevices.getUserMedia({audio:true});
                if(!active()||document.hidden){release();return;}
                const chunks=[];
                recorder=new MediaRecorder(stream,{mimeType});
                recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};
                recorder.onstop=()=>{
                    release();
                    if(!active())return;
                    stop.remove();
                    const ext=mimeType.includes('mp4')?'m4a':mimeType.includes('ogg')?'ogg':'webm';
                    choose(new File(chunks,'Nota.'+ext,{type:mimeType}));
                };
                recorder.start();
                const start=Date.now();
                stop.disabled=false;stop.onclick=release;
                function tick(){
                    const seconds=Math.floor((Date.now()-start)/1000);
                    status.textContent=t('Grabando · ','Recording · ')+seconds+' s / 180 s';
                    if(seconds>=180)release();
                }
                timer=setInterval(tick,500);tick();
            }catch(e){
                release();stop.remove();
                status.textContent=t('Permite el micrófono o adjunta un audio desde +.','Allow microphone access or attach audio from +.');
            }
        }
        async function list(){
            const path=base+'/quotes?reply_to='+snapshot.reply_to+'&last_id='+snapshot.last_id;
            status.textContent=t('Buscando cotizaciones…','Loading quotes…');
            try{
                const data=await api(path);
                if(!active())return;
                status.textContent=data.items.length?'':t('Esta ficha no tiene cotizaciones.','No quotes for this contact.');
                if(!data.items.length)return;
                const select=el('select','',controls);
                select.setAttribute('aria-label',title.textContent);
                el('option',t('Selecciona una cotización','Choose a quote'),select).value='';
                for(const q of data.items)el('option',q.number+' · $'+q.amount+' MXN · '+q.status,select).value=q.id;
                select.onchange=async()=>{
                    const id=Number(select.value),seq=++ticket;
                    reset();
                    if(!id)return;
                    try{
                        const res=await api(path+'&quote_id='+id,'GET',null,null,true);
                        if(!active()||seq!==ticket)return;
                        quote={quote_id:id,version:res.headers.get('X-Quote-Version')};
                        show(res.blob,data.items.find(q=>q.id===id).number+'.pdf');
                        send.hidden=false;
                    }catch(e){if(seq===ticket)report(e);}
                };
            }catch(e){report(e);}
        }
        send.onclick=async()=>{
            if(!active()||busy||(!file&&!quote))return;
            busy=send.disabled=cancel.disabled=true;controls.inert=true;
            status.textContent=t('Enviando…','Sending…');
            try{
                const result=quote?await api(base+'/quotes','POST',{...snapshot,...quote,confirm:true}):
                    await api(base+'/media','POST',{blob:file,meta:{...snapshot,name:file.name,voice:mode==='voice',confirm:true}});
                if(!active())return;
                if(result.state==='failed'||result.state==='unknown'){
                    status.textContent=InboxReplies.label(result.state,t,result.meta_error_code);send.hidden=true;
                }else close();
            }catch(e){report(e);send.hidden=true;}
            finally{busy=cancel.disabled=false;done?.();}
        };
        if(mode==='file'){
            const input=el('input','',controls);
            input.type='file';input.accept=accept;
            input.setAttribute('aria-label',title.textContent);
            input.onchange=()=>{if(input.files[0])choose(input.files[0]);};
            el('small',t('Fotos, video, audio, PDF, Word o Excel · hasta 16 MB','Photos, video, audio, PDF, Word or Excel · up to 16 MB'),controls);
            input.click();
        }else if(mode==='voice')record();
        else if(mode==='quotes')list();
        else view();
    }
    return {link,open};
})();
