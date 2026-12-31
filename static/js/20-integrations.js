/* The pilot is intentionally separate from live contacts and manual Inbox entries. */
const Integrations = (() => {
    const url='/api/wa-pilot';
    const el=id=>document.getElementById('wa-'+id);
    const modal=el('dialog');
    const t=(es,en)=>NuraI18n.currentLang==='es'?es:en;
    let enabled=false, ticket=0, reply=null;
    const healthUrl='/api/inbox/whatsapp/health';
    let poll=null, generation=0;
    function healthLabel(state){
        return ({
            operational:t('Operativo','Operational'),failed:t('Último envío fallido','Last send failed'),
            blocked:t('Bloqueo reportado por Meta','Block reported by Meta'),
            limited:t('Envíos limitados','Messaging limited'),
            delivered_with_alerts:t('Entrega confirmada con avisos de Meta','Delivered with Meta alerts'),
            denied:t('Consulta rechazada','Check denied'),unavailable:t('Sin conexión verificada','Connection unverified'),
            configuration:t('Revisar configuración','Check configuration'),mismatch:t('Línea incorrecta','Line mismatch'),
            attention:t('Por verificar','Verification pending'),off:t('Desactivado','Off')
        })[state]||t('Por verificar','Verification pending');
    }
    async function health(){
        const res=await fetch(healthUrl,{cache:'no-store'});
        if(!res.ok)throw Error();
        const info=await res.json();
        return info.status && Array.isArray(info.checks) && Array.isArray(info.attempts)?info:null;
    }
    function badge(info){
        const b=document.getElementById('ib-health');
        if(!b)return;
        b.hidden=!info||info.status==='off';
        b.textContent=b.hidden?'':'WhatsApp · '+healthLabel(info.status);
        b.dataset.state=info?.status||'off';
    }
    function watch(){
        if(!enabled)return;
        const session=generation;
        const tick=async()=>{
            if(document.hidden)return;
            if(modal.open){if(!reply&&!el('refresh').disabled)refresh();return;}
            let data;
            try{data=await health();}catch{data={status:'unavailable'};}
            if(session===generation&&!modal.open)badge(data);
        };
        clearInterval(poll);
        poll=setInterval(tick,60000);
        tick();
    }
    function issuesFor(item){
        const names={
            PHONE_NUMBER:t('Línea','Number'),WABA:t('Cuenta de mensajes','Messaging account'),
            BUSINESS:t('Negocio','Business'),APP:t('Aplicación','App')
        };
        return (item.issues||[]).map(issue=>{
            const codes=issue.codes.map(code=>'Meta '+code);
            return [names[issue.entity],healthLabel(issue.status),...codes].join(' · ');
        });
    }
    function advice(item){
        const has=(kind,code)=>item?.issues?.some(i=>i.entity===kind&&i.codes.includes(code));
        const tips=[];
        if(has('BUSINESS',131000))tips.push(t('Revisa el perfil del negocio en Meta, incluido el nombre legal, el país y el sitio web.',
            'Check the business profile in Meta, including legal name, country and website.'));
        if(has('BUSINESS',141010))tips.push(t('Revisa la verificación del negocio.','Check business verification.'));
        if(has('WABA',141006))tips.push(t('El aviso de pago afecta a conversaciones iniciadas por el negocio.',
            'The payment alert applies to business-initiated conversations.'));
        return tips.join(' ');
    }
    function showHealth(data){
        badge(data);
        const s=el('status');
        s.dataset.mode=data.status==='operational'?'reply':['attention','limited','delivered_with_alerts'].includes(data.status)?'wait':'error';
        s.textContent=healthLabel(data.status);
        el('intro').textContent=t('Inbox · Consulta automática de la línea cada 15 min.','Inbox · Automatic line check every 15 min.');
        const last=data.attempts[0];
        const current=data.checks[0];
        const code=current?.code||last?.code;
        const tips=advice(current);
        const standard=code===10?t('Revisa los permisos de la app y las dos cuentas en Meta.','Check app permissions and both accounts in Meta.'):
            code===190?t('Revisa la vigencia de la credencial.','Check credential expiration.'):
            t('Operativo requiere una consulta vigente y una entrega confirmada tras el último reinicio.','Operational requires a current check and a confirmed delivery since restart.');
        el('hint').textContent=[tips,(!tips||code)?standard:''].filter(Boolean).join(' ');
        const box=el('history');
        function entry(title,item,detail){
            const row=document.createElement('article');
            const when=document.createElement('small');
            when.textContent=title+' · '+new Date(item.at).toLocaleString(t('es-MX','en-US'));
            const p=document.createElement('p');
            p.textContent=detail+(item.code?' · Meta '+item.code:'');
            row.append(when,p);
            box.append(row);
        }
        data.checks.forEach((item,i)=>entry(i?t('Incidencia','Incident'):t('Última consulta','Last check'),item,
            item.status==='reachable'?t('Línea accesible','Line accessible'):
                issuesFor(item).join('\n')||healthLabel(item.status)));
        data.attempts.forEach(item=>entry(t('Envío','Send'),item,label(item.state)));
    }
    function clear(){
        ticket++;
        reply=null;
        el('history').replaceChildren();
        el('message').value='';
        el('report').textContent='';
        el('status').textContent='';
        el('hint').textContent='';
        el('form').hidden=true;
        el('send').disabled=false;
        el('refresh').disabled=false;
    }
    function reset(){
        clearInterval(poll); generation++; badge(null);
        if(modal.open) modal.close();
        clear();
    }
    function configure(user){
        reset();
        enabled=!!user && user.role==='OWNER_ADMIN' && hasModule('CORE',user);
        el('settings').hidden=!enabled;
        el('settings-title').textContent=t('Integraciones','Integrations');
        el('settings-hint').textContent=t('WhatsApp · Entorno de prueba','WhatsApp · Test environment');
        el('open').textContent=t('Administrar','Manage');
    }
    const label=state=>({
        received:t('Recibido','Received'),pending:t('En proceso','Processing'),accepted:t('Aceptado por Meta','Accepted by Meta'),
        unknown:t('Sin confirmar','Unconfirmed'),failed:t('Fallido','Failed'),sent:t('Enviado','Sent'),
        delivered:t('Entregado','Delivered'),read:t('Leído','Read')
    })[state]||'—';
    async function refresh(){
        if(!enabled||!modal.open)return;
        const seq=++ticket;
        const prev=reply;
        reply=null;
        el('refresh').disabled=true;
        el('form').hidden=true;
        el('status').textContent=t('Consultando…','Loading…');
        el('history').replaceChildren();
        el('hint').textContent='';
        try{
            const info=await health();
            if(seq!==ticket||!modal.open)return;
            if(info&&info.status!=='off'){showHealth(info);return;}
            badge(null);
            const res=await fetch(url,{cache:'no-store'});
            if(!res.ok) throw Error();
            const data=await res.json();
            if(seq!==ticket || !modal.open)return;
            const status=el('status');
            status.dataset.mode=!data.enabled?'off':data.sending?'reply':'read';
            if(!data.enabled){
                status.textContent=t('Desactivado','Off');
                el('hint').textContent=t('Se necesita un número de prueba de Meta y configurar el servidor. Tu WhatsApp actual no cambia.','A Meta test number and server configuration are required. Your current WhatsApp stays unchanged.');
                return;
            }
            status.textContent=(data.sending?t('Respuestas habilitadas','Replies enabled'):t('Solo recepción','Receive only'))+' · •••• '+data.peer;
            const box=el('history');
            for(const m of data.items){
                const item=document.createElement('article');
                item.className=m.state==='received'?'wa-in':'wa-out';
                const when=document.createElement('small');
                when.textContent=label(m.state)+' · '+new Date(m.created).toLocaleString(t('es-MX','en-US'));
                const body=document.createElement('p');
                body.textContent=m.body;
                item.append(when,body);
                box.append(item);
            }
            reply=data.reply_to;
            if(prev!==reply)el('message').value='';
            el('form').hidden=!reply;
            el('hint').textContent=reply?t('Una respuesta por mensaje de prueba. Solo durante las primeras 24 horas.','One reply per test message within 24 hours.'):
                data.sending?t('Escribe desde el teléfono autorizado al número de prueba y pulsa Actualizar.','Message the test number from the approved phone, then refresh.'):
                t('Los envíos están desactivados. Pulsa Actualizar para consultar mensajes.','Sending is off. Refresh to check messages.');
            box.scrollTop=box.scrollHeight;
        }catch{
            if(seq===ticket) el('status').textContent=t('No se pudo consultar la conexión.','Unable to check the connection.');
        }finally{if(seq===ticket)el('refresh').disabled=false;}
    }
    function open(){
        if(!enabled)return;
        reset();
        el('title').textContent=t('Integraciones','Integrations');
        el('close').textContent=t('Cerrar','Close');
        el('refresh').textContent=t('Actualizar','Refresh');
        el('intro').textContent=t('Solo pruebas · Sin acceso a clientes ni al historial personal.','Testing only · No access to customers or personal history.');
        el('message').placeholder=t('Respuesta de prueba','Test reply');
        el('message').setAttribute('aria-label',el('message').placeholder);
        el('send').textContent=t('Enviar prueba','Send test');
        el('report').textContent='';
        modal.showModal();
        refresh();
    }
    el('form').onsubmit=async event=>{
        event.preventDefault();
        const body=el('message').value.trim();
        if(!enabled||!reply||!body||el('send').disabled)return;
        if(!confirm(t('¿Enviar este mensaje real al teléfono de prueba autorizado?','Send this real message to the approved test phone?')))return;
        const seq=++ticket;
        const data={reply_to:reply,body,confirm:true};
        reply=null;
        el('send').disabled=el('refresh').disabled=true;
        el('form').hidden=true;
        el('report').textContent=t('Consultando a Meta…','Contacting Meta…');
        try{
            const res=await fetch(url+'/reply',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},body:JSON.stringify(data)});
            if(!res.ok) throw Error();
            const result=await res.json();
            if(seq===ticket) el('report').textContent=label(result.state);
        }catch{
            if(seq===ticket)el('report').textContent=t('No se confirmó el envío. Revisa el historial antes de continuar.','Send not confirmed. Check history before continuing.');
        }finally{
            if(seq===ticket){el('send').disabled=false;await refresh();}
        }
    };
    el('open').onclick=open;
    el('refresh').onclick=()=>{el('report').textContent='';refresh();};
    el('close').onclick=reset;
    modal.oncancel=clear;
    return {configure,open,reset,watch};
})();
