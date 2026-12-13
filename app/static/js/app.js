'use strict';

// Treat remote text, localStorage and model output as text at every DOM boundary.
window.ui = Object.freeze({
    element(tag, className = '', text = null) {
        const element = document.createElement(tag);
        element.className = className;
        if (text !== null) element.textContent = String(text);
        return element;
    },
    safeImageURL(value) {
        try {
            const url = new URL(value, window.location.origin);
            return ['http:', 'https:'].includes(url.protocol) ? url.href : '';
        } catch {
            return '';
        }
    },
    // A cover <img> that falls back to the generated default cover (see the error listener below),
    // or that default cover when there is no source cover. Null when neither exists.
    coverImage(value, novelId) {
        const id = Number(novelId);
        const fallback = Number.isSafeInteger(id) && id > 0 ? `/covers/default/${id}.svg` : '';
        const source = this.safeImageURL(value || '');
        if (!source && !fallback) return null;
        const image = this.element('img');
        image.alt = '';
        image.loading = 'lazy';
        image.referrerPolicy = 'no-referrer';
        if (source && fallback) image.dataset.fallback = fallback;
        image.src = source || fallback;
        return image;
    },
    toastContents(toast, message, iconName, iconColor) {
        const icon = this.element('i', `w-4 h-4 flex-shrink-0 ${iconColor}`);
        icon.setAttribute('data-lucide', iconName);
        const close = this.element('button', 'text-slate-400 hover:text-white text-xs pl-1', '✕');
        close.type = 'button';
        close.setAttribute('aria-label', 'Đóng thông báo');
        close.addEventListener('click', () => toast.remove());
        toast.setAttribute('role', 'status');
        toast.replaceChildren(icon, this.element('div', 'flex-1 leading-snug', message), close);
    },
});

// Covers hot-linked from the source are often refused (the source blocks other sites), which left a
// broken-image icon on every card. A cover image swaps to its data-fallback once: the generated
// default cover, or "hide" to drop the image. Without one, an image inside .tt-cover just goes away
// and the coloured frame stays. Capture phase, because error events do not bubble; app.js loads in
// <head>, so this is listening before the first <img> exists.
window.addEventListener('error', (event) => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement)) return;
    const fallback = image.dataset.fallback;
    if (fallback && fallback !== 'hide' && !image.dataset.fellBack) {
        image.dataset.fellBack = '1';
        image.src = fallback;
    } else if (fallback || image.closest('.tt-cover')) {
        image.remove();
    }
}, true);

// Cookies stay HttpOnly; only the per-session CSRF value is exposed to page JS.
(() => {
    const originalFetch = window.fetch.bind(window);
    let csrfPromise = null;
    window.fetch = async (input, options = {}) => {
        const url = new URL(input instanceof Request ? input.url : input, window.location.origin);
        const method = (options.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
        const authenticated = document.querySelector('meta[name="admin-authenticated"]')?.content === 'true';
        if (authenticated && url.origin === window.location.origin && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
            csrfPromise ||= originalFetch('/api/auth/csrf', { credentials: 'same-origin' }).then(async response => {
                if (!response.ok) throw new Error('Phiên quản trị đã hết hạn. Hãy đăng nhập lại.');
                const data = await response.json();
                if (!data.csrf_token) throw new Error('Không lấy được mã bảo vệ phiên đăng nhập.');
                return data.csrf_token;
            }).catch(error => { csrfPromise = null; throw error; });
            const headers = new Headers(options.headers || (input instanceof Request ? input.headers : undefined));
            headers.set('X-CSRF-Token', await csrfPromise);
            return originalFetch(input, { ...options, headers, credentials: 'same-origin' });
        }
        return originalFetch(input, options);
    };
})();

document.addEventListener('click', async event => {
    const logout = event.target.closest('[data-admin-logout]');
    if (logout) {
        try {
            const response = await fetch('/admin/logout', { method: 'POST' });
            if (!response.ok) throw new Error('Không thể đăng xuất. Hãy thử lại.');
            window.location.assign('/admin/login');
        } catch (error) {
            window.showToast(error.message, 'error');
        }
        return;
    }
    const button = event.target.closest('[data-novel-action]');
    if (!button) return;
    const data = button.dataset;
    const id = Number(data.novelId);
    if (!Number.isSafeInteger(id) || id < 1) return;
    if (data.novelAction === 'download') {
        window.openRangeDownloadModal(id, data.title, Number(data.translated), Number(data.total));
    } else if (data.novelAction === 'favorite') {
        window.toggleFavoriteNovel(id, data.title, data.cover, data.author, Number(data.total));
    } else if (data.novelAction === 'vote') {
        await window.handleVoteRequestNovel(id);
    }
});

// Offline reading: the service worker keeps assets and the chapters being read.
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => { /* private mode or an unsupported browser: the site works without it */ });
    });
}

// Home page hero: rotates the featured stories ([data-feature]). Only classes and attributes
// change; every slide is rendered by the server. The progress bar's own animation decides when to
// move on, so the bar and the change always agree. No rotation when the reader prefers less motion.
document.addEventListener('DOMContentLoaded', () => {
    const root = document.querySelector('[data-feature]');
    if (!root) return;
    const slides = [...root.querySelectorAll('[data-feature-slide]')];
    const tabs = [...root.querySelectorAll('[data-feature-tab]')];
    if (slides.length < 2) return;
    const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
    let current = 0;

    slides.forEach((slide, index) => {
        slide.hidden = false;
        if (index !== current) { slide.classList.add('is-off'); slide.inert = true; }
    });

    const show = (index) => {
        current = (index + slides.length) % slides.length;
        slides.forEach((slide, i) => {
            const active = i === current;
            slide.classList.toggle('is-active', active);
            slide.classList.toggle('is-off', !active);
            slide.inert = !active;
        });
        tabs.forEach((tab, i) => {
            tab.classList.toggle('is-active', i === current);
            tab.setAttribute('aria-selected', i === current ? 'true' : 'false');
        });
    };

    const play = () => { if (!calm.matches) root.dataset.playing = ''; };
    const pause = () => { root.dataset.paused = ''; };
    const resume = () => { delete root.dataset.paused; };
    play();
    calm.addEventListener?.('change', () => { if (calm.matches) delete root.dataset.playing; else play(); });

    root.addEventListener('animationend', (event) => {
        if (event.animationName === 'tt-feature-prog' && event.target.closest('.tt-feature-tab.is-active')) show(current + 1);
    });
    root.addEventListener('click', (event) => {
        const tab = event.target.closest('[data-feature-tab]');
        const step = event.target.closest('[data-feature-step]');
        if (tab) show(Number(tab.dataset.featureTab));
        else if (step) show(current + Number(step.dataset.featureStep));
        else return;
        // A reader who picks a story wants to look at it: stop turning pages for them.
        delete root.dataset.playing;
    });
    root.addEventListener('keydown', (event) => {
        if (!event.target.closest('[data-feature-tab]')) return;
        if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft' && event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        show(current + (event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : -1));
        tabs[current]?.focus();
        delete root.dataset.playing;
    });
    root.addEventListener('mouseenter', pause);
    root.addEventListener('mouseleave', resume);
    root.addEventListener('focusin', pause);
    root.addEventListener('focusout', (event) => { if (!root.contains(event.relatedTarget)) resume(); });
    document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); else resume(); });
});
