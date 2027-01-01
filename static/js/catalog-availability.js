// Read-only catalog snapshots. Never allocate stock, even when the same item appears twice.
window.NuraAvailability = (() => {
    const day = 86400000;
    const units = n => (n/100).toLocaleString('es-MX',{maximumFractionDigits:2});
    function hundredths(value){
        const n = Number(value), scaled = Math.round(n*100);
        return value !== null && value !== '' && Number.isSafeInteger(scaled) && scaled>=0 &&
            scaled/100 === n ? scaled : NaN;
    }
    function node(tag,text){
        const el=document.createElement(tag);
        el.textContent=text;
        return el;
    }
    function reading(entry, need, now){
        const qty=hundredths(entry?.qty), at=Date.parse(entry?.at);
        if(!Number.isFinite(qty) || !Number.isFinite(at)) return {label:'Sin dato',state:'unknown'};
        const stamp=(entry.source==='file'?'Archivo':'Externo')+' · '+new Date(at).toLocaleString('es-MX');
        if(!Number.isFinite(now) || now-at>day || now<at)
            return {label:'Verificar · Último dato '+units(qty),state:'unknown',stamp};
        if(!Number.isSafeInteger(need) || need<=0)
            return {label:'Revisa la cantidad',state:'unknown',stamp};
        return qty>=need ? {label:units(qty)+' disponibles',state:'ok',stamp} :
            {label:units(qty)+' disponibles · Faltan '+units(need-qty),state:'short',stamp};
    }
    function mount(root){
        const title=node('strong','Existencias por sucursal');
        const refresh=node('button','Actualizar');
        refresh.type='button';
        const header=document.createElement('header');
        header.append(title,refresh);
        const status=node('p','');
        status.setAttribute('role','status');
        const results=document.createElement('div');
        root.className='branch-stock';
        root.replaceChildren(header,status,results);
        root.hidden=true;
        let key='', requested=new Map(), response, controller, loaded, timer, disposed=false;
        function draw(){
            if(!response || disposed)return;
            const now=Date.parse(response.checked_at)+(performance.now()-loaded);
            const rows=new Map(response.items.map(row=>[row.id,row]));
            const products=[], branches=new Set();
            for(const [id,need] of requested){
                const row=rows.get(id);
                if(row?.type==='service')continue;
                products.push({need,stock:row?.stock,name:row?[row.name,row.code].filter(Boolean).join(' · '):'Artículo no disponible #'+id});
                for(const name of Object.keys(row?.stock||{}))branches.add(name);
            }
            root.hidden=!products.length;
            if(root.hidden)return;
            const expanded=new Set([...results.querySelectorAll('details[open]')].map(el=>el.dataset.branch));
            results.replaceChildren();
            const groups=[...branches].map(branch=>{
                const lines=products.map(p=>({...p,...reading(p.stock?.[branch],p.need,now)}));
                const state=lines.some(x=>x.state==='short')?'short':lines.some(x=>x.state==='unknown')?'unknown':'ok';
                return {branch,lines,state};
            }).sort((a,b)=>Number(b.state==='ok')-Number(a.state==='ok')||a.branch.localeCompare(b.branch,'es'));
            const labels={ok:'Cantidad suficiente',short:'Faltantes',unknown:'Por verificar'};
            status.textContent=groups.length?'Solo productos del catálogo. No se reservan unidades.':
                'Sin datos de existencias para estos productos. Confirma la disponibilidad.';
            for(const {branch,lines,state} of groups){
                const group=document.createElement('details');
                group.dataset.branch=branch;
                group.dataset.state=state;
                group.open=expanded.has(branch);
                const summary=node('summary',branch+' · '+labels[state]);
                group.append(summary);
                for(const line of lines){
                    const count=Number.isSafeInteger(line.need)&&line.need>0?' × '+units(line.need):'';
                    const box=document.createElement('div');
                    box.append(node('strong',line.name+count),node('span',line.label));
                    if(line.stamp)box.append(node('small',line.stamp));
                    group.append(box);
                }
                results.append(group);
            }
            if(!groups.length)for(const p of products)results.append(node('div',p.name+' · Sin dato'));
        }
        function cancel(){
            controller?.abort();
            clearTimeout(timer);
            response=null;
        }
        async function load(){
            cancel();
            results.replaceChildren();
            root.hidden=!requested.size;
            if(root.hidden)return;
            status.textContent='Consultando existencias…';
            refresh.disabled=true;
            controller=new AbortController();
            const {signal}=controller;
            const params=new URLSearchParams();
            for(const id of requested.keys())params.append('item_id',id);
            try{
                const res=await fetch('/api/commerce/catalog/availability?'+params,{signal,credentials:'same-origin',cache:'no-store'});
                if(!res.ok)throw Error();
                const data=await res.json();
                if(signal.aborted)return;
                loaded=performance.now();
                response=data;
                draw();
                // Expire old readings even when a draft stays open.
                const expiry=data.items.flatMap(i=>Object.values(i.stock||{})).map(x=>
                    Date.parse(x.at)+day-Date.parse(data.checked_at)).filter(ms=>ms>=0);
                if(expiry.length)timer=setTimeout(()=>{if(!disposed && root.isConnected)load();},Math.min(...expiry)+100);
            }catch{
                if(signal.aborted)return;
                response=null;
                results.replaceChildren();
                status.textContent='No se pudieron verificar las existencias. Vuelve a consultar.';
            }finally{if(!signal.aborted)refresh.disabled=false;}
        }
        refresh.onclick=load;
        function update(lines){
            if(disposed)return;
            const next=new Map();
            for(const line of lines){
                if(!line.item_id)continue;
                const count=line.quantity100===undefined?hundredths(line.quantity):line.quantity100;
                const total=(next.get(line.item_id)??0)+(count>0?count:NaN);
                next.set(line.item_id,Number.isSafeInteger(total)?total:NaN);
            }
            const ids=[...next.keys()].join(',');
            if(ids===key && [...next].every(([id,n])=>Object.is(requested.get(id),n)))return;
            requested=next;
            if(ids!==key){key=ids;load();}else draw();
        }
        return {update,dispose(){disposed=true;cancel();root.replaceChildren();root.hidden=true;}};
    }
    return {mount};
})();
