"""Browser-level checks for the screen theme, independent of Tailwind's CDN."""
from tests.test_broker_frontend import _run_cdp_eval


def test_mobile_appearance_follows_the_user_between_sign_in_and_the_sidebar():
    result = _run_cdp_eval("""(async () => {
        const by = selector => document.querySelector(selector);
        const root = document.documentElement;
        const wall = () => getComputedStyle(by('#nura-wall'), '::before').backgroundImage;
        const card = () => getComputedStyle(by('#auth-view .fintech-card')).backgroundImage;
        const login = by('#auth-view .nura-glass-switch');
        const sidebar = by('#app-sidebar .nura-glass-switch');
        const theme = by('#app-sidebar .nura-theme-switch');
        const email = by('#auth-email');
        email.value = 'test@example.invalid';
        const image = new Image();
        image.src = '/static/img/cristal.webp';
        await image.decode();
        const original = wall().includes('cristal.webp') && card().includes('gradient') &&
            getComputedStyle(by('#auth-submit-btn')).backgroundColor === 'rgb(0, 102, 204)' &&
            by('link[href*="/appearance.css"]').media === 'screen';
        login.click();
        const plain = root.dataset.nuraGlass === 'off' && sidebar.getAttribute('aria-checked') === 'false' &&
            localStorage.getItem('nura_glass') === 'off' && wall() === 'none' && card() === 'none';
        theme.click();
        await Promise.all(email.getAnimations().map(animation => animation.finished));
        const night = root.dataset.nuraTheme === 'dark' && localStorage.getItem('nura_theme') === 'dark' &&
            getComputedStyle(email).color === 'rgb(248, 250, 252)' && card() === 'none';
        sidebar.click();
        const frosted = login.getAttribute('aria-checked') === 'true' && wall().includes('cristal.webp') &&
            root.dataset.nuraTheme === 'dark' && getComputedStyle(by('#mobile-commercial-nav')).gridAutoFlow === 'column';
        root.lang = 'en';
        await Promise.resolve();
        const translated = login.textContent.trim() === 'Glass' && theme.getAttribute('aria-label') === 'Light mode';
        root.lang = 'es';
        by('#auth-view .nura-theme-switch').click();
        await Promise.resolve();
        const restored = root.dataset.nuraTheme === 'light' && sidebar.textContent.trim() === 'Cristal' &&
            theme.getAttribute('aria-label') === 'Modo oscuro' && email.value === 'test@example.invalid';
        return {original, plain, night, frosted, translated, restored};
    })()""", viewport_width=390)
    assert all(result.values()), result


def test_reduced_transparency_without_storage_and_saved_choices_on_load():
    result = _run_cdp_eval("""(async () => {
        // Use a new document for each boot, without touching the CRM session.
        async function boot(blockStorage) {
            const frame = document.createElement('iframe');
            document.body.append(frame);
            const win = frame.contentWindow;
            const doc = win.document;
            doc.body.append(document.querySelector('#nura-appearance-tools').cloneNode(true));
            doc.body.insertAdjacentHTML('beforeend', '<div class="nura-appearance"></div>');
            win.matchMedia = query => ({
                matches: query.includes('prefers-reduced-transparency'), addEventListener() {}
            });
            if (blockStorage) {
                Object.defineProperty(win, 'localStorage', {get() {throw new Error('Storage unavailable');}});
            }
            const script = doc.createElement('script');
            script.src = document.querySelector('script[src*="/appearance.js"]').src;
            await new Promise((resolve, reject) => {
                script.onload = resolve;
                script.onerror = reject;
                doc.head.append(script);
            });
            const {nuraGlass, nuraTheme} = doc.documentElement.dataset;
            doc.dispatchEvent(new win.Event('DOMContentLoaded'));
            doc.querySelector('.nura-glass-switch').click();
            const changed = doc.documentElement.dataset.nuraGlass !== nuraGlass;
            frame.remove();
            return {nuraGlass, nuraTheme, changed};
        }
        localStorage.setItem('nura_glass', 'on');
        localStorage.setItem('nura_theme', 'dark');
        return {blocked: await boot(true), restored: await boot(false)};
    })()""")
    assert result["blocked"] == {"nuraGlass": "off", "nuraTheme": "light", "changed": True}
    assert result["restored"] == {"nuraGlass": "on", "nuraTheme": "dark", "changed": True}
