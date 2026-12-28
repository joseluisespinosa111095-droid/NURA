// Apply the browser's appearance before first paint, independently of CRM sessions.
(() => {
    'use strict';
    const root = document.documentElement;
    const forced = matchMedia('(forced-colors: active)');
    const opaque = matchMedia('(prefers-reduced-transparency: reduce)');
    const shimmer = matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)');

    function read(key) {
        try { return localStorage.getItem(key); } catch { return null; }
    }

    function save(key, value) {
        try { localStorage.setItem(key, value); } catch { /* Use in-memory controls in private browsing. */ }
    }

    let glass = read('nura_glass');
    let dark = read('nura_theme') === 'dark';
    let effect, theme;

    function sync() {
        const active = !forced.matches && (glass === 'on' || (glass !== 'off' && !opaque.matches));
        const night = !forced.matches && dark;
        root.dataset.nuraGlass = active ? 'on' : 'off';
        root.dataset.nuraTheme = night ? 'dark' : 'light';
        effect?.setAttribute('aria-checked', String(active));
        theme?.setAttribute('aria-checked', String(night));
    }
    sync();
    forced.addEventListener('change', sync);
    opaque.addEventListener('change', sync);

    document.addEventListener('DOMContentLoaded', () => {
        effect = document.querySelector('#profile-appearance .nura-glass-switch');
        theme = document.querySelector('#profile-appearance .nura-theme-switch');
        effect?.addEventListener('click', () => {
            glass = root.dataset.nuraGlass === 'on' ? 'off' : 'on';
            save('nura_glass', glass);
            sync();
        });
        theme?.addEventListener('click', () => {
            dark = !dark;
            save('nura_theme', dark ? 'dark' : 'light');
            sync();
        });
        sync();
    }, { once: true });

    // Move a highlight on the hovered surface only. Never intercept a tap or scroll.
    let frame;
    document.addEventListener('pointermove', event => {
        if (frame || !shimmer.matches || root.dataset.nuraGlass !== 'on') return;
        const surface = event.target.closest('.fintech-card, .home-shortcut, .btn-primary, .nura-btn-primary, .ag-primary, .d-primary');
        if (!surface) return;
        frame = requestAnimationFrame(() => {
            frame = null;
            const { left, width } = surface.getBoundingClientRect();
            if (width) surface.style.setProperty('--nura-glint', Math.round((event.clientX - left) * 100 / width) + '%');
        });
    }, { passive: true });
})();
