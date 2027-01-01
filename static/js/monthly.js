/* Scoped, read-only view. The server sets both cutoffs in the business time zone. */
const MonthlyReport = (() => {
    function render(root,data,t,esc,choose){
        const {selected:s,previous:p,balances:b}=data;
        const locale=t('es-MX','en-US');
        const number=(n,options={})=>n.toLocaleString(locale,options);
        const money=n=>n==null?'—':'$'+number(n/100,{minimumFractionDigits:2,maximumFractionDigits:2});
        const pct=n=>n==null?'—':number(n/100,{maximumFractionDigits:2})+'%';
        const day=x=>new Date(x.through).toLocaleString(locale,{day:'numeric',month:'short',year:'numeric',
            ...(data.current?{hour:'2-digit',minute:'2-digit'}:{}),timeZone:data.timezone});
        const when=x=>new Date(x.month+'-01T12:00:00Z').toLocaleDateString(locale,{year:'numeric',month:'long',timeZone:'UTC'});
        const delta=key=>{
            const now=s[key],before=p[key];
            if(now==null||before==null||(!before && key!=='conversion_bp'))return '';
            const v=key==='conversion_bp'?(now-before)/100:(now-before)*100/before;
            return '<span class="mr-delta">'+(v>0?'+':'')+number(v,{maximumFractionDigits:1})+
                (key==='conversion_bp'?t(' puntos',' pp'):'%')+'</span>';
        };
        function metric(key,label,note,format=money){
            return '<article class="fintech-card"><h3>'+label+'</h3><strong>'+format(s[key])+'</strong>'+
                '<div>'+note+'</div><small>'+esc(when(p))+' · '+format(p[key])+' '+delta(key)+'</small></article>';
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
                ${t('Comparación hasta el ','Compared through ')}${esc(day(p))}</p>
            <div class="mr-summary">
                ${metric('sold',t('Ventas totales','Total sales'),number(s.sales)+t(' ventas',' sales'))}
                ${metric('ticket',t('Ticket promedio','Average ticket'),t('Por venta registrada','Per recorded sale'))}
                ${metric('collected',t('Total cobrado','Collected'),number(s.payments)+t(' pagos',' payments'))}
                ${metric('conversion_bp',t('Cotización a venta','Quote to sale'),s.converted+' / '+s.quotes+t(' cotizaciones',' quotes'),pct)}
            </div>
            <p>${t('La conversión cuenta las cotizaciones creadas en el mes con una venta registrada al corte. Las ventas directas se incluyen en ventas y ticket.','Conversion counts quotes created in the month with a sale by the cutoff. Direct sales count towards sales and average ticket.')}</p>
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
    return {render};
})();
