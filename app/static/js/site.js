'use strict';
// Tìm Truyện: shared behaviour of the public pages (loaded at the end of <body>, before page scripts).
//
// Rules kept from the old inline script:
//  * novel titles, covers and anything from localStorage are untrusted text: textContent / ui.element only;
//  * nothing personal is rendered by the server for anonymous visitors (pages are edge-cached),
//    so favourites, history and the theme live in this browser and sync to the account when signed in.
// No inline handlers: elements carry data-action="..." and one delegated listener runs them, so the page
// keeps working under the strict Content-Security-Policy (CSP_MODE=enforce).

(function () {
    const root = document.documentElement;
    const body = document.body;

    // ---------- Icons (lucide, loaded with defer) ----------
    let iconTimer = null;
    function refreshIcons() {
        clearTimeout(iconTimer);
        iconTimer = setTimeout(() => { if (window.lucide) window.lucide.createIcons(); }, 0);
    }
    window.refreshIcons = refreshIcons;

    function icon(name, className) {
        const element = ui.element('i', className || 'w-4 h-4');
        element.setAttribute('data-lucide', name);
        return element;
    }

    // ---------- Storage helpers ----------
    function readJSON(key, fallback) {
        try {
            const value = JSON.parse(localStorage.getItem(key));
            return value === null || value === undefined ? fallback : value;
        } catch (error) {
            return fallback;
        }
    }
    function writeJSON(key, value) {
        try { localStorage.setItem(key, JSON.stringify(value)); } catch (error) { /* private mode or full */ }
    }
    window.readJSON = readJSON;
    window.writeJSON = writeJSON;

    // ---------- Theme (whole site, also the reading page) ----------
    const THEMES = ['tim', 'tim-black', 'tim-sepia', 'tim-light'];
    const THEME_COLOR = { 'tim': '#0b1120', 'tim-black': '#000000', 'tim-sepia': '#f4ecd8', 'tim-light': '#f3f5f9' };

    function currentTheme() {
        return THEMES.includes(root.dataset.theme) ? root.dataset.theme : 'tim';
    }
    function setTheme(theme, save = true) {
        if (!THEMES.includes(theme)) theme = 'tim';
        root.dataset.theme = theme;
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.setAttribute('content', THEME_COLOR[theme]);
        if (save) {
            try { localStorage.setItem('site_theme', theme); } catch (error) { /* ignore */ }
            const prefs = readJSON('reader_prefs', {});
            if (prefs && typeof prefs === 'object') { prefs.theme = theme; writeJSON('reader_prefs', prefs); }
            if (window.isUserLoggedIn) debouncedSyncUserData();
        }
        document.querySelectorAll('[data-theme-set]').forEach(button => {
            button.setAttribute('aria-pressed', String(button.dataset.themeSet === theme));
        });
        document.dispatchEvent(new CustomEvent('tt:theme', { detail: theme }));
    }
    window.setTheme = setTheme;
    window.currentTheme = currentTheme;

    // ---------- Toasts ----------
    const TOAST_ICON = { success: 'check-circle', error: 'alert-triangle', warning: 'sparkles', info: 'info' };
    function showToast(message, type = 'info', iconName = null, duration = 3200) {
        const container = document.getElementById('toastContainer');
        if (!container) return;
        const toast = ui.element('div', 'tt-toast');
        toast.dataset.enter = '';
        const colour = { success: 'text-success', error: 'text-error', warning: 'text-warning', info: 'text-info' }[type] || 'text-info';
        ui.toastContents(toast, message, iconName || TOAST_ICON[type] || 'info', colour);
        container.appendChild(toast);
        refreshIcons();
        requestAnimationFrame(() => requestAnimationFrame(() => delete toast.dataset.enter));
        setTimeout(() => {
            toast.dataset.enter = '';
            setTimeout(() => toast.remove(), 300);
        }, duration);
    }
    window.showToast = showToast;

    // ---------- Favourites ("Tủ truyện") ----------
    // A removed favourite is kept for a while as {id, removed: true, savedAt} so the removal reaches the
    // account: the server merges by newest savedAt, and dropping the entry made it come back on next sync.
    const TOMBSTONE_DAYS = 60;

    function allFavoriteEntries() {
        const values = readJSON('user_favorites', []);
        if (!Array.isArray(values)) return [];
        const cutoff = Date.now() - TOMBSTONE_DAYS * 86400000;
        return values.filter(value => value && Number.isSafeInteger(value.id) && value.id > 0
            && (!value.removed || Date.parse(value.savedAt || '') > cutoff));
    }
    function getFavorites() {
        return allFavoriteEntries().filter(value => !value.removed && typeof value.title === 'string');
    }
    function saveFavorites(entries) {
        writeJSON('user_favorites', Array.isArray(entries) ? entries : []);
        updateFavBadge();
    }
    function updateFavBadge() {
        const count = getFavorites().length;
        document.querySelectorAll('[data-fav-count]').forEach(badge => {
            badge.textContent = count ? String(count) : '';
            if (count) delete badge.dataset.zero; else badge.dataset.zero = '';
        });
    }
    function isFavorite(novelId) {
        return getFavorites().some(item => item.id === novelId);
    }
    function toggleFavoriteNovel(novelId, title, coverUrl, author, totalChap) {
        const adding = !isFavorite(novelId);
        const others = allFavoriteEntries().filter(item => item.id !== novelId);
        const now = new Date().toISOString();
        const entry = adding
            ? { id: novelId, title: String(title || ''), cover: String(coverUrl || ''), author: String(author || ''), total: Number(totalChap) || 0, savedAt: now }
            : { id: novelId, removed: true, savedAt: now };
        saveFavorites([entry, ...others]);
        updateFavoriteButtonState(novelId, adding);
        showToast(adding ? 'Đã lưu vào tủ truyện' : 'Đã bỏ khỏi tủ truyện', adding ? 'success' : 'info', adding ? 'bookmark-check' : 'bookmark-minus');
        if (adding) fetch(`/api/novels/${novelId}/favorite`, { method: 'POST' }).catch(() => { /* the count is a nicety */ });
        if (window.isUserLoggedIn) debouncedSyncUserData();
    }
    function updateFavoriteButtonState(novelId, isFav) {
        document.querySelectorAll(`[data-novel-action="favorite"][data-novel-id="${Number(novelId)}"]`).forEach(button => {
            button.setAttribute('aria-pressed', String(isFav));
            button.classList.toggle('is-active', isFav);
            const label = button.querySelector('[data-fav-label]');
            if (label) label.textContent = isFav ? (button.dataset.onLabel || 'Đã lưu') : (button.dataset.offLabel || 'Lưu vào tủ');
            const glyph = button.querySelector('[data-fav-icon]');
            if (glyph) {
                glyph.replaceChildren(icon(isFav ? 'bookmark-check' : 'bookmark-plus', 'w-4 h-4'));
                refreshIcons();
            }
        });
    }
    function syncFavoriteButtons() {
        const saved = new Set(getFavorites().map(item => item.id));
        const seen = new Set();
        document.querySelectorAll('[data-novel-action="favorite"][data-novel-id]').forEach(button => {
            const id = Number(button.dataset.novelId);
            if (seen.has(id)) return;
            seen.add(id);
            updateFavoriteButtonState(id, saved.has(id));
        });
    }
    Object.assign(window, { getFavorites, saveFavorites, updateFavBadge, toggleFavoriteNovel, updateFavoriteButtonState, isFavorite });

    // ---------- Reading history ----------
    function getReadingHistory() {
        const history = readJSON('reading_history', {});
        return history && typeof history === 'object' && !Array.isArray(history) ? history : {};
    }
    function saveReadingHistory(history) {
        writeJSON('reading_history', history);
    }
    function updateReadingProgress(novelId, novelTitle, chapterIndex, chapterTitle, extra) {
        const history = getReadingHistory();
        const previous = history[String(novelId)] || {};
        history[String(novelId)] = Object.assign({
            novel_id: Number(novelId),
            novel_title: String(novelTitle || ''),
            chapter_index: Number(chapterIndex),
            chapter_title: String(chapterTitle || ''),
            updated_at: new Date().toISOString(),
        }, previous.cover && !(extra && extra.cover) ? { cover: previous.cover } : {}, extra || {});
        saveReadingHistory(history);
        if (window.isUserLoggedIn) debouncedSyncUserData();
    }
    // The history used to be copied into a cookie that went with every request: drop it.
    if (document.cookie.includes('tdv_read_history=')) document.cookie = 'tdv_read_history=;path=/;max-age=0;SameSite=Lax';
    Object.assign(window, { getReadingHistory, saveReadingHistory, updateReadingProgress });

    // ---------- Account sync ----------
    window.isUserLoggedIn = body.dataset.loggedIn === 'true';

    function getReadingData() {
        const prefs = readJSON('reader_prefs', {});
        return { favorites: allFavoriteEntries(), reading_history: getReadingHistory(), preferences: prefs && typeof prefs === 'object' ? prefs : {} };
    }
    function applyAccountData(data) {
        if (!data || typeof data !== 'object') return;
        if (Array.isArray(data.favorites)) saveFavorites(data.favorites);
        if (data.reading_history && typeof data.reading_history === 'object') saveReadingHistory(data.reading_history);
        if (data.preferences && typeof data.preferences === 'object') {
            writeJSON('reader_prefs', data.preferences);
            if (THEMES.includes(data.preferences.theme) && data.preferences.theme !== currentTheme()) setTheme(data.preferences.theme, false);
        }
        syncFavoriteButtons();
    }
    let syncTimeout = null;
    function debouncedSyncUserData() {
        clearTimeout(syncTimeout);
        syncTimeout = setTimeout(() => syncUserData(false), 2000);
    }
    async function syncUserData(notify = false) {
        try {
            const res = await fetch('/api/user/sync', {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data: getReadingData() }),
            });
            if (res.ok) {
                const result = await res.json();
                applyAccountData(result.data);
                if (notify) showToast('Đã lưu tủ truyện vào tài khoản', 'success', 'cloud');
            } else if (notify) {
                showToast('Chưa lưu được tủ truyện. Bạn đăng nhập lại giúp nhé.', 'warning');
            }
        } catch (error) {
            if (notify) showToast('Mất kết nối, chưa lưu được tủ truyện. Bạn thử lại sau nhé.', 'error');
        }
    }
    Object.assign(window, { getReadingData, debouncedSyncUserData, syncUserData });

    // ---------- Sign in / register ----------
    function openUserAuthModal(tab = 'login') {
        switchAuthTab(tab);
        document.getElementById('user_auth_modal')?.showModal();
        refreshIcons();
    }
    function switchAuthTab(tab) {
        const login = tab !== 'register';
        document.getElementById('userLoginForm')?.toggleAttribute('hidden', !login);
        document.getElementById('userRegisterForm')?.toggleAttribute('hidden', login);
        document.querySelectorAll('[data-auth-tab]').forEach(button => button.setAttribute('aria-pressed', String((button.dataset.authTab === 'login') === login)));
        const title = document.getElementById('userAuthModalTitle');
        if (title) title.textContent = login ? 'Đăng nhập' : 'Tạo tài khoản';
    }
    function setBusy(button, busy, text) {
        if (!button) return;
        button.disabled = busy;
        if (busy) {
            button.dataset.label = button.dataset.label || button.textContent.trim();
            button.replaceChildren(ui.element('span', 'loading loading-spinner loading-xs'), document.createTextNode(' ' + text));
        } else {
            button.replaceChildren(document.createTextNode(button.dataset.label || text));
        }
    }
    async function handleUserLogin(event) {
        event.preventDefault();
        const button = document.getElementById('btnLoginSubmit');
        setBusy(button, true, 'Đang đăng nhập...');
        try {
            const res = await fetch('/api/user/login', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: document.getElementById('loginUsername').value.trim(),
                    password: document.getElementById('loginPassword').value,
                    initial_data: getReadingData(),
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Đăng nhập không thành công');
            if (data.user && data.user.data) applyAccountData(data.user.data);
            showToast(`Chào ${data.user.display_name || data.user.username}, đọc vui nhé!`, 'success', 'sparkles');
            setTimeout(() => window.location.reload(), 500);
        } catch (error) {
            showToast(error.message, 'error');
            setBusy(button, false, 'Đăng nhập');
        }
    }
    async function handleUserRegister(event) {
        event.preventDefault();
        const button = document.getElementById('btnRegSubmit');
        setBusy(button, true, 'Đang tạo tài khoản...');
        try {
            const res = await fetch('/api/user/register', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: document.getElementById('regUsername').value.trim(),
                    password: document.getElementById('regPassword').value,
                    display_name: document.getElementById('regDisplayName').value.trim(),
                    avatar: document.getElementById('regAvatar').value,
                    initial_data: getReadingData(),
                    turnstile_token: document.querySelector('#userRegisterForm [name="cf-turnstile-response"]')?.value || '',
                }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Đăng ký không thành công');
            showToast(`Tạo tài khoản xong. Chào ${data.user.display_name || data.user.username}!`, 'success', 'sparkles');
            setTimeout(() => window.location.reload(), 500);
        } catch (error) {
            showToast(error.message, 'error');
            setBusy(button, false, 'Tạo tài khoản');
        }
    }
    async function handleUserLogout() {
        try {
            await fetch('/api/user/logout', { method: 'POST' });
            // Chapters cached for offline reading may carry this reader's name: drop them.
            if (navigator.serviceWorker && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage({ type: 'clear' });
            showToast('Đã đăng xuất', 'info');
            setTimeout(() => window.location.reload(), 400);
        } catch (error) {
            window.location.reload();
        }
    }
    Object.assign(window, { openUserAuthModal, switchAuthTab, handleUserLogin, handleUserRegister, handleUserLogout });

    // ---------- Donation ----------
    function openDonateModal() {
        document.getElementById('donate_modal')?.showModal();
        refreshIcons();
    }
    window.openDonateModal = openDonateModal;

    // ---------- Search sheet (phones) ----------
    function openSearch() {
        const sheet = document.getElementById('searchSheet');
        if (!sheet) { window.location.href = '/tim-kiem'; return; }
        sheet.dataset.open = '';
        body.style.overflow = 'hidden';
        setTimeout(() => sheet.querySelector('input')?.focus(), 30);
    }
    function closeSearch() {
        const sheet = document.getElementById('searchSheet');
        if (!sheet) return;
        delete sheet.dataset.open;
        body.style.overflow = '';
    }
    window.openSearch = openSearch;

    // ---------- Novel actions shared by cards and the novel page ----------
    // app.js routes [data-novel-action] clicks to these three functions.
    async function handleVoteRequestNovel(novelId) {
        try {
            const res = await fetch(`/api/novels/${novelId}/request-translation`, { method: 'POST' });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Chưa gửi được, bạn thử lại sau nhé.');
            document.querySelectorAll(`[data-vote-count="${Number(novelId)}"], #voteCountBadge_${Number(novelId)}`).forEach(badge => {
                badge.textContent = String(data.request_count);
            });
            showToast('Đã ghi nhận. Truyện nhiều người xin sẽ được dịch trước.', 'success', 'rocket');
        } catch (error) {
            showToast(error.message || 'Mất kết nối, bạn thử lại sau nhé.', 'error');
        }
    }
    function openRangeDownloadModal(novelId, title, maxTranslated, totalChapters = maxTranslated) {
        const modal = document.getElementById('range_download_modal');
        if (!modal) return;
        document.getElementById('dlNovelId').value = novelId;
        document.getElementById('dlNovelTitle').textContent = String(title || '');
        document.getElementById('dlMaxTranslated').textContent = String(maxTranslated);
        document.getElementById('dlStartChapter').value = 1;
        const end = document.getElementById('dlEndChapter');
        end.value = maxTranslated > 0 ? Math.min(maxTranslated, 100) : 1;
        end.max = Math.max(totalChapters, 1);
        modal.showModal();
        refreshIcons();
    }
    async function handleExecuteRangeDownload(event) {
        event.preventDefault();
        const novelId = Number(document.getElementById('dlNovelId').value);
        const start = document.getElementById('dlStartChapter').value;
        const end = document.getElementById('dlEndChapter').value;
        const format = document.querySelector('input[name="dlFormat"]:checked')?.value || 'epub';
        const lang = document.getElementById('dlLang')?.value || 'vi';
        const button = document.getElementById('btnConfirmDownload');
        button.disabled = true;
        try {
            if (!Number.isSafeInteger(novelId) || novelId < 1) throw new Error('Không rõ truyện cần tải.');
            if (Number(end) < Number(start)) throw new Error('Chương kết thúc phải từ chương bắt đầu trở đi.');
            showToast('Đang chuẩn bị file...', 'info', 'download');
            const params = new URLSearchParams({ format, start, end, lang });
            const response = await fetch(`/api/novels/${novelId}/download?${params}`);
            if (!response.ok) {
                const data = await response.json().catch(() => ({}));
                throw new Error(typeof data.detail === 'string' ? data.detail : 'Chưa tạo được file, bạn thử lại sau nhé.');
            }
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement('a');
            link.href = url;
            link.download = `truyen-${novelId}-${start}-${end}-${lang}.${format === 'txt' ? 'txt' : 'epub'}`;
            document.body.appendChild(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 60000);
            document.getElementById('range_download_modal').close();
            showToast('File đã sẵn sàng.', 'success');
        } catch (error) {
            showToast(error.message || 'Mất kết nối, bạn thử lại sau nhé.', 'error');
        } finally {
            button.disabled = false;
        }
    }
    Object.assign(window, { handleVoteRequestNovel, openRangeDownloadModal, handleExecuteRangeDownload });

    // ---------- One listener for every data-action ----------
    const actions = {
        'donate': () => openDonateModal(),
        'login': () => openUserAuthModal('login'),
        'register': () => openUserAuthModal('register'),
        'logout': () => handleUserLogout(),
        'sync': () => syncUserData(true),
        'open-search': () => openSearch(),
        'close-search': () => closeSearch(),
        'close-dialog': (element) => element.closest('dialog')?.close(),
        'auth-tab': (element) => switchAuthTab(element.dataset.authTab),
        'theme': (element) => setTheme(element.dataset.themeSet),
        'scroll-top': () => window.scrollTo({ top: 0, behavior: 'smooth' }),
        'tea-tier': (element) => {
            document.querySelectorAll('[data-action="tea-tier"]').forEach(button => button.setAttribute('aria-pressed', String(button === element)));
            const note = document.getElementById('teaNote');
            if (note && element.dataset.teaNote) note.textContent = element.dataset.teaNote;
        },
        'reg-avatar': (element) => {
            const input = document.getElementById('regAvatar');
            if (input) input.value = element.dataset.avatar;
            document.querySelectorAll('[data-action="reg-avatar"]').forEach(button => button.setAttribute('aria-pressed', String(button === element)));
        },
    };
    window.ttActions = actions;  // page scripts add their own entries

    document.addEventListener('click', event => {
        const element = event.target.closest('[data-action]');
        if (!element) return;
        const run = actions[element.dataset.action];
        if (!run) return;
        if (element.tagName === 'A' && element.getAttribute('href') === '#') event.preventDefault();
        run(element, event);
    });
    document.addEventListener('submit', event => {
        const form = event.target;
        if (form.id === 'userLoginForm') handleUserLogin(event);
        else if (form.id === 'userRegisterForm') handleUserRegister(event);
        else if (form.id === 'rangeDownloadForm') handleExecuteRangeDownload(event);
    });
    // Filter forms that apply on change (genre page): no inline onchange under the strict CSP.
    document.addEventListener('change', event => {
        const form = event.target.closest('form[data-autosubmit]');
        if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
    });
    document.querySelectorAll('form[data-autosubmit] [data-autosubmit-button]').forEach(button => { button.hidden = true; });
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape') closeSearch();
        const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName) || event.target.isContentEditable;
        if (!typing && event.key === '/' && !document.querySelector('.tt-reader')) {
            const input = window.matchMedia('(min-width: 768px)').matches ? document.getElementById('navSearchInput') : null;
            event.preventDefault();
            if (input) input.focus(); else openSearch();
        }
    });

    // ---------- Start ----------
    setTheme(currentTheme(), false);
    updateFavBadge();
    syncFavoriteButtons();
    document.addEventListener('DOMContentLoaded', () => {
        refreshIcons();
        if (window.location.hash === '#donate') setTimeout(openDonateModal, 100);
    });
    if (document.readyState !== 'loading') refreshIcons();
})();
