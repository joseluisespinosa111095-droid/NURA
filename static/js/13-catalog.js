// Each screen owns its query, pending request and result page.
window.NuraCatalog = (() => {
    'use strict';
    const size = 24;
    function pages({input, bar, results, render, footer, type = () => 'all'}) {
        bar.classList.add('catalog-pages');
        bar.innerHTML = '<span role="status"></span><button type="button" hidden>Anterior</button>' +
            '<button type="button" hidden>Siguiente</button><button type="button" hidden>Reintentar</button>';
        const [status, prev, next, retry] = bar.children;
        if (footer) {
            footer.classList.add('catalog-pages');
            footer.replaceChildren(prev.cloneNode(true), next.cloneNode(true));
            footer.onclick = e => {
                if (e.target.tagName !== 'BUTTON') return;
                const action = e.target === footer.firstElementChild ? prev : next;
                bar.scrollIntoView({block:'center'});
                action.click();
            };
        }
        let controller, timer, offset = 0;
        function clear() {
            clearTimeout(timer);
            controller?.abort();
            prev.hidden = next.hidden = retry.hidden = true;
            if (footer) footer.hidden = true;
            status.textContent = '';
            results.replaceChildren();
        }
        async function load(start = 0) {
            clear();
            offset = start;
            const query = new URLSearchParams({limit:size, offset});
            if (input.value.trim()) query.set('search', input.value.trim());
            if (type() !== 'all') query.set('item_type', type());
            status.textContent = 'Buscando…';
            controller = new AbortController();
            const {signal} = controller;
            try {
                const res = await fetch('/api/commerce/items?' + query, {
                    signal, credentials:'same-origin', cache:'no-store'
                });
                if (signal.aborted) return;
                if (res.status === 401) return window.mostrarAuthView?.();
                if (!res.ok) throw Error();
                const {items, total} = await res.json();
                if (signal.aborted) return;
                if (!Array.isArray(items) || !Number.isSafeInteger(total)) throw Error();
                if (!items.length && offset) return load(0);
                status.textContent = total <= size
                    ? total + (total === 1 ? ' resultado' : ' resultados')
                    : (offset + 1) + '–' + (offset + items.length) + ' de ' + total;
                prev.hidden = offset === 0;
                next.hidden = offset + items.length >= total;
                if (footer) {
                    footer.hidden = prev.hidden && next.hidden;
                    footer.firstElementChild.hidden = prev.hidden;
                    footer.lastElementChild.hidden = next.hidden;
                }
                render(items);
                results.scrollTop = 0;
            } catch {
                if (signal.aborted) return;
                status.textContent = 'No se pudo cargar el catálogo.';
                retry.hidden = false;
            }
        }
        prev.onclick = () => load(Math.max(0, offset - size));
        next.onclick = () => load(offset + size);
        retry.onclick = () => load(offset);
        input.maxLength = 120;
        input.oninput = () => {
            clear();
            status.textContent = 'Buscando…';
            timer = setTimeout(() => load(), 200);
        };
        input.onkeydown = e => {
            if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                load();
            }
        };
        return {load, clear, reload:() => load(offset)};
    }

    function code(item) {
        return item.sku ? 'SKU ' + item.sku : item.barcode ? 'Código ' + item.barcode : '';
    }
    function description(item) {
        const prefix = code(item);
        return prefix ? (prefix + ' · ' + item.name).slice(0, 255) : item.name;
    }
    function picker(root, choose) {
        root.classList.add('catalog-picker');
        root.innerHTML = '<div><input type="search" autocomplete="off" class="fintech-input" ' +
            'aria-label="Buscar en catálogo" placeholder="Nombre, SKU o código">' +
            '<button type="button" aria-expanded="false">Ver catálogo</button></div>' +
            '<section hidden><div></div><div class="catalog-options"></div></section>';
        const input = root.querySelector('input'), toggle = root.querySelector('button');
        const panel = root.querySelector('section'), [bar, results] = panel.children;
        const pager = pages({input, bar, results, render(items) {
            if (!items.length) results.textContent = 'Sin coincidencias. Prueba otro nombre o código.';
            for (const item of items) {
                const button = document.createElement('button');
                button.type = 'button';
                const label = document.createElement('strong');
                label.textContent = item.name;
                button.setAttribute('aria-label', 'Agregar ' + description(item));
                const details = document.createElement('span');
                details.textContent = [code(item), item.sku && item.barcode, item.brand, item.attributes,
                    Number(item.unit_price).toLocaleString('es-MX',{style:'currency',currency:'MXN'}) + ' MXN']
                    .filter(Boolean).join(' · ');
                const add = document.createElement('span');
                add.textContent = '+ Agregar';
                button.append(label, details, add);
                button.onclick = () => {
                    choose(item, description(item));
                    input.value = '';
                    expand(false);
                    toggle.focus({preventScroll:true});
                };
                results.append(button);
            }
        }});
        function expand(open) {
            panel.hidden = !open;
            toggle.textContent = open ? 'Cerrar' : 'Ver catálogo';
            toggle.setAttribute('aria-expanded', String(open));
            if (!open) pager.clear();
        }
        toggle.onclick = () => {
            expand(panel.hidden);
            if (!panel.hidden) pager.load();
        };
        input.addEventListener('input', () => expand(true));
        input.addEventListener('keydown', e => {
            if (e.key === 'Enter' && !e.isComposing) expand(true);
        });
        return () => { pager.clear(); root.replaceChildren(); };
    }
    return {pages, picker, code};
})();
