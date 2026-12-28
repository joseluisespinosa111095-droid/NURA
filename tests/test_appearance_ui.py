"""Browser-level checks for the screen theme, independent of Tailwind's CDN."""
from tests.test_broker_frontend import _run_cdp_eval


def test_mobile_appearance_only_in_settings_and_applies_to_sign_in():
    result = _run_cdp_eval("""(async () => {
        const by = selector => document.querySelector(selector);
        const root = document.documentElement;
        const wall = () => getComputedStyle(by('#nura-wall'), '::before').backgroundImage;
        const card = () => getComputedStyle(by('#auth-view .fintech-card')).backgroundImage;
        const controls = '[data-lang-switch], .nura-glass-switch, .nura-theme-switch';
        const settings = by('#tab-perfil #profile-appearance');
        const exclusive = document.querySelectorAll(controls).length === 4 &&
            settings.querySelectorAll(controls).length === 4 &&
            !by('#auth-view').querySelector(controls) && !by('#app-sidebar').querySelector(controls);
        const glass = settings.querySelector('.nura-glass-switch');
        const theme = settings.querySelector('.nura-theme-switch');
        const email = by('#auth-email');
        email.value = 'test@example.invalid';
        const image = new Image();
        image.src = '/static/img/cristal.webp';
        await image.decode();
        const original = wall().includes('cristal.webp') && card().includes('gradient') &&
            getComputedStyle(by('#auth-submit-btn')).backgroundColor === 'rgb(0, 102, 204)' &&
            by('link[href*="/appearance.css"]').media === 'screen';
        glass.click();
        const plain = root.dataset.nuraGlass === 'off' && glass.getAttribute('aria-checked') === 'false' &&
            localStorage.getItem('nura_glass') === 'off' && wall() === 'none' && card() === 'none';
        theme.click();
        await Promise.all(email.getAnimations().map(animation => animation.finished));
        const night = theme.getAttribute('aria-checked') === 'true' && root.dataset.nuraTheme === 'dark' && localStorage.getItem('nura_theme') === 'dark' &&
            getComputedStyle(email).color === 'rgb(248, 250, 252)' && card() === 'none';
        glass.click();
        const frosted = glass.getAttribute('aria-checked') === 'true' && wall().includes('cristal.webp') &&
            root.dataset.nuraTheme === 'dark' && getComputedStyle(by('#mobile-commercial-nav')).gridAutoFlow === 'column';
        await NuraI18n.setLanguage('en');
        const translated = glass.textContent.trim() === 'Glass' && theme.textContent.trim() === 'Dark mode';
        await NuraI18n.setLanguage('es');
        theme.click();
        const restored = root.dataset.nuraTheme === 'light' && glass.textContent.trim() === 'Cristal' &&
            theme.getAttribute('aria-checked') === 'false' && theme.textContent.trim() === 'Modo oscuro' &&
            email.value === 'test@example.invalid';
        return {exclusive, original, plain, night, frosted, translated, restored};
    })()""", viewport_width=390)
    assert all(result.values()), result


def test_appearance_reachable_without_admin_permissions_and_language_saved_to_account():
    result = _run_cdp_eval("""(async () => {
        const by = selector => document.querySelector(selector);
        const updates = [];
        window.fetch = async (url, opts = {}) => {
            if (url === '/api/auth/me/language' && opts.method === 'PATCH') {
                const body = JSON.parse(opts.body);
                updates.push(body.preferred_language);
                return Response.json(body);
            }
            return Response.json({items: [], total: 0});
        };
        currentUser = {id: 7, email: 'test@example.invalid', role: 'SALES_AGENT', enabled_modules: ['CORE']};
        by('#app-view').classList.remove('hidden');
        await NuraI18n.setLanguage('en');
        by('#side-btn-perfil').click();
        const panel = by('#tab-perfil.active #profile-appearance');
        const reachable = panel.offsetWidth > 0 && by('#appearance-title').textContent === 'Appearance' &&
            [...panel.querySelectorAll('button')].every(btn => btn.offsetHeight >= 44);
        const pick = async lang => {
            const btn = panel.querySelector('[data-lang-switch="' + lang + '"]');
            btn.click();
            for (let i = 0; i < 50 && btn.disabled; i++) await new Promise(r => setTimeout(r, 10));
            return btn.getAttribute('aria-pressed') === 'true' && !btn.disabled &&
                currentUser.preferred_language === lang && localStorage.getItem('nura_lang') === lang &&
                by('#profile-lang-status').textContent.includes('✓');
        };
        const spanish = await pick('es') && by('#appearance-title').textContent === 'Apariencia' &&
            by('#appearance-language').textContent === 'Idioma';
        const english = await pick('en') && by('#appearance-title').textContent === 'Appearance';
        openProfileSection('personal');
        const unique = !by('#profile-modal-body button[onclick*="setLanguage"]');
        return {reachable, spanish, english, unique, updates};
    })()""")
    assert result == {"reachable": True, "spanish": True, "english": True,
                      "unique": True, "updates": ["es", "en"]}


def test_reduced_transparency_without_storage_and_saved_choices_on_load():
    result = _run_cdp_eval("""(async () => {
        // Use a new document for each boot, without touching the CRM session.
        async function boot(blockStorage) {
            const frame = document.createElement('iframe');
            document.body.append(frame);
            const win = frame.contentWindow;
            const doc = win.document;
            doc.body.append(document.querySelector('#profile-appearance').cloneNode(true));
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
