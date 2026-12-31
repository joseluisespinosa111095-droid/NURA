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
            blocked:t('Avisos de Meta','Meta alerts'),
            stale:t('Monitor sin datos recientes','Monitor data out of date'),
            templates_only:t('Acceso limitado a plantillas','Templates-only access'),
            changed:t('Cambió el acceso de la cuenta','Account access changed'),
            access_unknown:t('Acceso sin verificar','Account access unverified'),
            credential:t('Credencial rechazada','Credential rejected'),
            line_blocked:t('Meta bloqueó la línea o la app','Meta blocked the number or app'),
            missing_messaging:t('Falta permiso para enviar','Messaging permission missing'),
            missing_management:t('Falta permiso de gestión','Management permission missing'),
            missing_both:t('Faltan los dos permisos de WhatsApp','Both WhatsApp permissions missing'),
            unverified:t('Permisos sin verificar','Permissions unverified'),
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
    function tone(state){
        if(state==='operational')return 'reply';
        return ['attention','limited','blocked','delivered_with_alerts','stale','unverified','changed','access_unknown','missing_management','unavailable'].includes(state)?'wait':'error';
    }
    function badge(info){
        const b=document.getElementById('ib-health');
        if(!b)return;
        b.hidden=!info||info.status==='off';
        const label=b.hidden?'':'WhatsApp · '+healthLabel(info.status);
        if(label!==b.textContent)b.textContent=label;
        b.dataset.state=info?.status||'off';
        b.dataset.mode=tone(info?.status);
        const alert=document.getElementById('ib-wa-alert');
        if(!alert)return;
        const warn=!b.hidden && (tone(info.status)==='error'||['stale','unverified','changed','access_unknown','missing_management','unavailable'].includes(info.status));
        const message=warn?b.textContent+' · '+t('Ver detalles','View details'):'';
        if(alert.textContent!==message)alert.textContent=message;
        alert.dataset.mode=b.dataset.mode;
        alert.hidden=!warn;
    }
    function bindingVisible(){
        const b=document.getElementById('ib-health');
        return b&&!b.hidden;
    }
    function watch(){
        if(!enabled)return;
        const session=++generation;
        const tick=async()=>{
            if(document.hidden)return;
            if(modal.open){if(!reply&&!el('refresh').disabled)refresh();return;}
            let data;
            try{data=await health();}catch{data=bindingVisible()?{status:'unavailable'}:null;}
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
            const status=issue.status==='blocked'?t('Bloqueo de Meta','Blocked by Meta'):healthLabel(issue.status);
            return [names[issue.entity],status,...codes].join(' · ');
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
    function stability(data){
        const section=el('stability');
        section.replaceChildren();
        section.hidden=!Array.isArray(data.timeline)||data.timeline.length!==192;
        if(section.hidden)return;
        const title=document.createElement('strong');
        title.textContent=t('Comprobaciones · 48 h','Checks · 48 h');
        const legend=document.createElement('p');
        const bar=document.createElement('div');
        bar.className='wa-track';
        bar.setAttribute('aria-hidden','true');
        const states=['critical','unknown','warning','clear','gap'];
        const names=[t('críticas','critical'),t('sin verificar','unverified'),t('con avisos','warnings'),t('sin avisos','clear'),t('sin datos','no data')];
        const totals=states.map(state=>data.timeline.filter(x=>x===state).length);
        legend.textContent=totals.map((n,i)=>n?n+' '+names[i]:'').filter(Boolean).join(' · ');
        for(let i=0;i<192;i+=4){
            const group=data.timeline.slice(i,i+4);
            const cell=document.createElement('span');
            cell.dataset.level=states.find(x=>group.includes(x))||'gap';
            cell.title=t('Hace ','About ')+(48-i/4)+t(' h',' h ago')+' · '+group.map(x=>names[states.indexOf(x)]).join(', ');
            bar.append(cell);
        }
        const caption=document.createElement('small');
        caption.textContent=t('Hace 48 h → Ahora · Cada barra resume cuatro consultas.','48 h ago → Now · Each bar groups four checks.');
        section.append(title,bar,caption,legend);
    }
    function showHealth(data){
        badge(data);
        const s=el('status');
        s.dataset.mode=tone(data.status);
        stability(data);
        s.textContent=healthLabel(data.status);
        el('intro').textContent=t('Inbox · Consulta automática de la línea cada 15 min.','Inbox · Automatic line check every 15 min.');
        const last=data.attempts[0];
        const current=data.checks[0];
        const code=current?.code||(data.status==='failed'?last?.code:null);
        const tips=advice(current);
        const action={
            templates_only:t('Revisa la asignación del usuario en la cuenta de mensajes. Solo puede ver y usar plantillas.','Check the user assignment on the messaging account. Only template viewing and use are assigned.'),
            changed:t('La asignación difiere de la probada. Confirma el permiso de envío en Meta.','Access differs from the tested configuration. Confirm messaging access in Meta.'),
            access_unknown:t('Meta no confirmó la asignación del usuario. Revisa la cuenta de mensajes.','Meta could not confirm the user assignment. Check the messaging account.'),
            credential:t('Revisa la vigencia de la credencial en Meta.','Check the credential in Meta.'),
            stale:t('El monitor lleva más de 17 minutos sin una lectura reciente. Revisa el servicio.','No recent check for over 17 minutes. Check the service.'),
            unverified:t('Meta no confirmó los permisos. Espera la siguiente revisión.','Meta did not confirm permissions. Wait for the next check.'),
            missing_messaging:'whatsapp_business_messaging',
            missing_management:'whatsapp_business_management',
            missing_both:'whatsapp_business_messaging · whatsapp_business_management'
        }[data.status];
        const standard=code===10?t('Revisa los permisos de la app y las dos cuentas en Meta.','Check app permissions and both accounts in Meta.'):
            code===190?t('Revisa la vigencia de la credencial.','Check credential expiration.'):
            t('Operativo requiere una consulta vigente y una entrega confirmada tras el último reinicio.','Operational requires a current check and a confirmed delivery since restart.');
        el('hint').textContent=[action||((!tips||code)?standard:''),tips].filter(Boolean).join(' ');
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
        function checkEntry(item,i){
            const details=issuesFor(item);
            if(!details.length)details.push(item.status==='reachable'?t('Línea accesible','Line accessible'):healthLabel(item.status));
            if(item.permissions)details.push(item.permissions==='granted'?t('Ambos permisos activos','Both permissions granted'):
                healthLabel(item.permissions==='unknown'?'unverified':item.permissions));
            if(item.access==='managed')details.push(t('Acceso de la cuenta confirmado','Account access confirmed'));
            else if(item.access&&item.permissions==='granted')details.push(healthLabel(item.access==='unknown'?'access_unknown':item.access));
            entry(i?t('Estado anterior','Previous status'):t('Última consulta','Last check'),item,details.join('\n'));
        }
        if(current)checkEntry(current,0);
        if(last)entry(t('Último envío','Last send'),last,label(last.state));
        data.checks.slice(1).forEach((item,i)=>checkEntry(item,i+1));
        data.attempts.slice(1).forEach(item=>entry(t('Envío','Send'),item,label(item.state)));
    }
    function clear(){
        ticket++;
        reply=null;
        el('history').replaceChildren();
        el('stability').replaceChildren();
        el('stability').hidden=true;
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
        el('stability').replaceChildren();
        el('stability').hidden=true;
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
        clear();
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
    el('close').onclick=()=>{modal.close();clear();};
    modal.oncancel=clear;
    return {configure,open,reset,watch};
})();
