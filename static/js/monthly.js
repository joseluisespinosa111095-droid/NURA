/* Owner report. The server sets the cutoffs in the business time zone. */
const MonthlyReport = (() => {
    function render(root,data,t,esc,choose){
        const {selected:s,previous:p,balances:b}=data;
        const {number,money,pct,day,when}=formats(t,data);
        const delta=(key,base)=>{
            const now=s[key],before=data[base][key];
            if(now==null||before==null||(!before && key!=='conversion_bp'))return '';
            const v=data.changes[base][key]/100;
            return '<span class="mr-delta">'+(v>0?'+':'')+number(v,{maximumFractionDigits:2})+
                (key==='conversion_bp'?t(' puntos',' pp'):'%')+'</span>';
        };
        function metric(key,label,note,format=money){
            return '<article class="fintech-card"><h3>'+label+'</h3><strong>'+format(s[key])+'</strong>'+
                '<div>'+note+'</div>'+['previous','annual'].map(base=>
                    '<small>'+esc(when(data[base]))+' · '+format(data[base][key])+' '+delta(key,base)+'</small>'
                ).join('')+'</article>';
        }
        const line=(title,value)=>'<div class="mr-line"><span>'+title+'</span><b>'+money(value)+'</b></div>';
        const methods=[['cash',t('Efectivo','Cash')],['card',t('Tarjeta','Card')],
            ['transfer',t('Transferencia','Transfer')],['other',t('Otro','Other')]];
        root.innerHTML=`<section class="mr" aria-labelledby="mr-heading">
            <header class="act-line">
                <h2 id="mr-heading">${esc(when(s))}</h2>
                <div class="mr-dates">
                    <button type="button" id="mr-prev" aria-label="${t('Mes anterior','Previous month')}">‹</button>
                    <input type="month" class="fintech-input" id="mr-month" aria-label="${t('Seleccionar mes','Select month')}"
                        min="1900-01" value="${esc(s.month)}" placeholder="AAAA-MM">
                    <button type="button" id="mr-next" aria-label="${t('Mes siguiente','Next month')}" ${data.current?'disabled':''}>›</button>
                    <button type="button" id="mr-current">${data.current?t('Actualizar','Refresh'):t('Este mes','This month')}</button>
                </div>
            </header>
            <p>${data.current?t('Corte al ','Through '):t('Cierre del ','Closed on ')}${esc(day(s))} · ${esc(data.timezone)} · MXN<br>
                ${t('Comparación hasta el ','Compared through ')}${esc(day(p))} ${t('y','and')} ${esc(day(data.annual))}</p>
            <div class="mr-dates mr-download">
                ${['xlsx','pdf'].map(fmt=>`<a href="/api/commerce/monthly-report?month=${encodeURIComponent(s.month)}&amp;export=${fmt}"
                    download="nura-${esc(s.month)}.${fmt}">${t('Descargar','Download')} ${fmt==='xlsx'?'Excel':'PDF'}</a>`).join('')}
            </div>
            <div class="mr-summary">
                ${metric('sold',t('Ventas totales','Total sales'),number(s.sales)+t(' ventas',' sales'))}
                ${metric('ticket',t('Ticket promedio','Average ticket'),t('Por venta registrada','Per recorded sale'))}
                ${metric('collected',t('Total cobrado','Collected'),number(s.payments)+t(' pagos',' payments'))}
                ${metric('conversion_bp',t('Cotización a venta','Quote to sale'),s.converted+' / '+s.quotes+t(' cotizaciones',' quotes'),pct)}
            </div>
            <p>${t('La conversión cuenta las cotizaciones creadas en el mes con una venta registrada al corte. Las ventas directas se incluyen en ventas y ticket.','Conversion counts quotes created in the month with a sale by the cutoff. Direct sales count towards sales and average ticket.')}</p>
            <section class="fintech-card mr-trend">
                <div class="act-line"><h3>${t('Últimos 12 meses','Last 12 months')}</h3>
                    <select id="mr-view" class="fintech-input" aria-label="${t('Indicador de la gráfica','Chart metric')}">
                        <option value="both">${t('Ventas y cobros','Sales and collections')}</option>
                        <option value="sold">${t('Ventas','Sales')}</option>
                        <option value="collected">${t('Cobros','Collections')}</option>
                        <option value="conversion_bp">${t('Conversión','Conversion')}</option>
                    </select>
                </div>
                <div id="mr-detail" class="mr-detail" aria-live="polite"></div>
                <div id="mr-bars" class="mr-bars"></div>
                <p>${t('Selecciona un mes para ver sus cifras.','Select a month to see its figures.')}
                    ${data.current?t('El último mes está en curso.','The last month is in progress.'):''}</p>
            </section>
            <div class="mr-balances">
                <section class="fintech-card">
                    <h3>${t('Metas del mes','Monthly targets')}</h3>
                    ${targets(s,data,t)}
                    <details><summary>${t('Editar metas','Edit targets')}</summary>
                        <form id="mr-goals">
                            ${['sold','collected'].map(key=>`<label>${key==='sold'?t('Ventas','Sales'):t('Cobros','Collections')} · MXN
                                <input class="fintech-input" inputmode="decimal" name="${key}" maxlength="13"
                                    placeholder="0.00" value="${data.goals[key]?(data.goals[key]/100).toFixed(2):''}"></label>`).join('')}
                            <small>${t('Deja el importe en blanco para quitar la meta.','Leave an amount blank to remove that target.')}</small>
                            <button type="submit">${t('Guardar metas','Save targets')}</button>
                            <div role="status"></div>
                        </form>
                    </details>
                </section>
                <section class="fintech-card">
                    <h3>${t('Desempeño por vendedor','Sales by team member')}</h3>
                    <p>${t('Cada venta, cotización y cobro se asigna a quien lo registró.','Each sale, quote and payment is credited to the person who recorded it.')}</p>
                    <div id="mr-sellers"></div>
                    <button type="button" class="act-link" id="mr-team-more">${t('Ver más','Show more')}</button>
                </section>
            </div>
            <section class="fintech-card">
                <div class="act-line"><h3>${t('Productos y servicios','Products and services')}</h3>
                    <select class="fintech-input" id="mr-sort" aria-label="${t('Ordenar por','Sort by')}">
                        <option value="amount">${t('Importe vendido','Sales amount')}</option>
                        <option value="quantity100">${t('Unidades','Units')}</option>
                    </select>
                </div>
                <div id="mr-products"></div>
                <button type="button" class="act-link" id="mr-more">${t('Ver más','Show more')}</button>
                ${data.excluded_sales?'<p role="status">'+t('Ventas incluidas en el total sin desglose verificable · ','Sales included without a verified breakdown · ')+Number(data.excluded_sales)+'</p>':''}
            </section>
            <div class="mr-balances">
                <section class="fintech-card"><h3>${t('Cobros del mes','Payments received')}</h3>
                    ${line(t('De ventas del mes','From this month’s sales'),s.collected-s.earlier_sales)}
                    ${line(t('De ventas anteriores','From earlier sales'),s.earlier_sales)}
                    <details><summary>${t('Por forma de pago','By payment method')}</summary>
                        ${methods.map(([key,name])=>line(name,data.methods[key]||0)).join('')}
                    </details>
                </section>
                <section class="fintech-card"><h3>${t('Por cobrar al corte','Receivables at cutoff')}</h3>
                    ${line(t('Saldo de todas las ventas','All outstanding sales'),b.balance)}
                    ${line(t('De ventas del mes','From this month’s sales'),b.new_balance)}
                    ${line(t('Saldo vencido','Overdue'),b.overdue)}
                    <p>${number(b.overdue_customers)+t(' clientes con atraso',' customers overdue')}</p>
                </section>
            </div>
        </section>`;
        const get=id=>root.querySelector('#mr-'+id);
        const input=get('month');
        input.max=data.latest_month;
        input.onchange=()=>{
            if(/^\d{4}-(0[1-9]|1[0-2])$/.test(input.value)&&input.value>=input.min&&input.value<=input.max)choose(input.value);
            else input.value=s.month;
        };
        get('prev').disabled=p.month<input.min;
        get('prev').onclick=()=>choose(p.month);
        get('next').onclick=()=>{
            const date=new Date(s.month+'-01T00:00:00Z');
            date.setUTCMonth(date.getUTCMonth()+1);
            choose(date.toISOString().slice(0,7));
        };
        get('current').onclick=()=>choose('');
        bindChart(root,data,t,esc,get('view'));
        let shown=4;
        function team(){
            get('sellers').innerHTML=data.sellers.slice(0,shown).map(row=>
                `<div class="mr-person">${line(esc(row.name||t('Sin atribuir','Unattributed')),row.sold)}
                    <small>${number(row.sales)} ${t('ventas','sales')} · ${number(row.quotes)} ${t('cotizaciones','quotes')}<br>
                    ${t('Ticket','Avg. sale')} ${money(row.ticket)} · ${t('Cobros','Collected')} ${money(row.collected)}</small></div>`
            ).join('')||'<p>'+t('Sin actividad en el mes.','No activity this month.')+'</p>';
            get('team-more').hidden=data.sellers.length<=shown;
        }
        get('team-more').onclick=()=>{shown+=12;team();};
        team();
        const form=get('goals');
        form.onsubmit=async event=>{
            event.preventDefault();
            const status=form.querySelector('[role=status]'), save=form.querySelector('button');
            if(save.disabled || !root.contains(form))return;
            const payload={month:s.month,revision:data.goals.revision};
            for(const key of ['sold','collected']){
                const raw=form.elements[key].value.trim().replace(',','.');
                const cents=raw?Math.round(Number(raw)*100):null;
                if(raw && (!/^\d{1,10}(?:\.\d{1,2})?$/.test(raw)||!cents)){
                    status.textContent=t('Usa importes positivos sin separador de miles y con hasta dos decimales.','Use positive amounts without thousands separators and up to two decimals.');
                    return;
                }
                payload[key]=cents;
            }
            save.disabled=true;
            status.textContent=t('Guardando…','Saving…');
            try{
                const response=await fetch('/api/commerce/monthly-report/goals',{method:'POST',
                    headers:{'Content-Type':'application/json','X-CSRF-Token':getCookie('csrf_token')},
                    body:JSON.stringify(payload)});
                if(response.status===409){
                    status.textContent=t('Otra persona cambió las metas. Vuelve a abrir el mes.','Targets changed. Reopen the month.');
                    return;
                }
                if(!response.ok)throw Error();
                if(root.contains(form))choose(s.month);
            }catch{
                status.textContent=t('No se pudo guardar. Reintenta.','Unable to save. Retry.');
            }finally{save.disabled=false;}
        };
        const sort=get('sort'),more=get('more');
        let limit=6;
        function products(){
            const field=sort.value;
            const rows=[...data.products].sort((a,b)=>b[field]-a[field]);
            const max=rows[0]?.[field]||1;
            more.hidden=rows.length<=limit;
            sort.hidden=!rows.length;
            get('products').innerHTML=rows.slice(0,limit).map(row=>
                '<div class="mr-product"><div class="mr-line"><span>'+esc(row.name)+'</span><b>'+money(row.amount)+'</b></div>'+
                '<div class="mr-line"><progress max="'+Number(max)+'" value="'+Number(row[field])+'" aria-label="'+esc(row.name)+'"></progress>'+
                '<small>'+number(row.quantity100/100)+t(' uds.',' units')+'</small></div></div>').join('')||
                '<p>'+t('Sin productos o servicios registrados en el mes.','No product or service details for this month.')+'</p>';
        }
        sort.onchange=()=>{limit=6;products();};
        more.onclick=()=>{limit+=12;products();};
        products();
    }
    function formats(t,data){
        const locale=t('es-MX','en-US');
        const number=(n,options={})=>n.toLocaleString(locale,options);
        const money=n=>n==null?'—':'$'+number(n/100,{minimumFractionDigits:2,maximumFractionDigits:2});
        const pct=n=>n==null?'—':number(n/100,{maximumFractionDigits:2})+'%';
        const day=x=>new Date(x.through).toLocaleString(locale,{day:'numeric',month:'short',year:'numeric',
            ...(data.current?{hour:'2-digit',minute:'2-digit'}:{}),timeZone:data.timezone});
        const when=x=>new Date(x.month+'-01T12:00:00Z').toLocaleDateString(locale,{year:'numeric',month:'long',timeZone:'UTC'});
        return {locale,number,money,pct,day,when};
    }

    function targets(s,data,t){
        const {money,pct}=formats(t,data);
        return ['sold','collected'].map(key=>{
            const goal=data.goals[key], label=key==='sold'?t('Ventas','Sales'):t('Cobros','Collections');
            return `<div class="mr-target"><div class="mr-line"><span>${label}</span>
                <b>${goal?pct(data.goals[key+'_bp']):t('Sin meta','Not set')}</b></div>
                ${goal?`<progress max="10000" value="${Math.min(10000,data.goals[key+'_bp'])}" aria-label="${label}"></progress>
                <small>${money(s[key])} / ${money(goal)} · ${s[key]>=goal?t('Meta lograda','Target reached'):
                    t('Faltan ','Remaining ')+money(goal-s[key])}</small>`:''}</div>`;
        }).join('');
    }

    function bindChart(root,data,t,esc,view){
        const bars=root.querySelector('.mr-bars'), detail=root.querySelector('.mr-detail');
        const {locale,money,pct,when}=formats(t,data);
        let selectedIndex=data.history.length-1;
        function chart(){
            const series=!view || view.value==='both'?['sold','collected']:[view.value];
            const labels={sold:t('Ventas','Sales'),collected:t('Cobros','Collections'),conversion_bp:t('Conversión','Conversion')};
            const peak=view?.value==='conversion_bp'?10000:Math.max(1,...data.history.flatMap(r=>series.map(key=>r[key])));
            const amount=(r,key)=>key==='conversion_bp'?pct(r[key])+' ('+r.converted+'/'+r.quotes+')':money(r[key]);
            function select(i){
                selectedIndex=i;
                const row=data.history[i];
                detail.innerHTML='<b>'+esc(when(row))+'</b>'+series.map(key=>
                    '<span class="mr-'+key+'">'+labels[key]+' '+amount(row,key)+'</span>').join('');
                Array.from(bars.children).forEach((el,j)=>el.setAttribute('aria-pressed',String(i===j)));
            }
            bars.innerHTML=data.history.map(row=>{
                const label=when(row)+' · '+series.map(key=>labels[key]+' '+amount(row,key)).join(' · ');
                const short=new Date(row.month+'-01T12:00:00Z').toLocaleString(locale,{timeZone:'UTC',month:'short'}).replace('.','');
                return `<button type="button" aria-label="${esc(label)}" title="${esc(label)}">
                    <span>${series.map(key=>`<i class="mr-${key}" style="height:${row[key]*100/peak}%"></i>`).join('')}</span>
                    ${esc(short.slice(0,3))}</button>`;
            }).join('');
            Array.from(bars.children).forEach((el,i)=>el.onclick=()=>select(i));
            select(selectedIndex);
        }
        if(view)view.onchange=chart;
        chart();
    }

    function home(root,data,t,open){
        const current=data.history.at(-1);
        const {when}=formats(t,data);
        root.innerHTML=`<div class="home-line">
                <h2>${t('Avance comercial','Sales performance')} · MXN</h2>
                <button type="button">${t('Ver reporte completo','View full report')} →</button>
            </div>
            <div class="home-progress-grid">
                <div><h3>${t('Metas de ','Targets for ')}${escapeHtml(when(current))}</h3>
                    ${targets(current,data,t)}
                </div>
                <div><h3>${t('Ventas y cobros · 12 meses','Sales and collections · 12 months')}</h3>
                    <div class="mr-detail" aria-live="polite"></div>
                    <div class="mr-bars"></div>
                </div>
            </div>`;
        root.querySelector('.home-line button').onclick=open;
        bindChart(root,data,t,escapeHtml);
        root.hidden=false;
    }
    return {render,home};
})();
