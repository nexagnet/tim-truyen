'use strict';

// Trang "Tìm truyện qua video" (docs/TIM-TRUYEN-QUA-VIDEO.md mục 7). Tên truyện, link và lý do đến từ
// radar và trang ngoài nên là dữ liệu không tin cậy: chỉ dựng bằng ui.element / textContent.
(() => {
    const root = document.querySelector('[data-lookup]');
    if (!root) return;
    const form = root.querySelector('[data-lookup-form]');
    const input = root.querySelector('[data-lookup-input]');
    const submit = root.querySelector('[data-lookup-submit]');
    const result = root.querySelector('[data-lookup-result]');
    const help = root.querySelector('[data-lookup-help]');
    const loggedIn = root.dataset.loggedIn === 'true';
    const el = (tag, className = '', text = null) => window.ui.element(tag, className, text);
    const POLL_MS = 5000;
    const POLL_FOR_MS = 120000;
    let pollTimer = null;
    let pollUntil = 0;
    let current = null;

    function icon(name, className = 'w-4 h-4') {
        const node = el('i', className);
        node.setAttribute('data-lucide', name);
        node.setAttribute('aria-hidden', 'true');
        return node;
    }

    function refresh() {
        if (window.refreshIcons) window.refreshIcons();
        else if (window.lucide) window.lucide.createIcons();
    }

    function show(...nodes) {
        result.replaceChildren(...nodes);
        result.hidden = false;
        if (help) help.hidden = true;
        refresh();
    }

    function toast(message, kind = 'success') {
        if (window.showToast) window.showToast(message, kind);
    }

    async function call(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
            credentials: 'same-origin',
        });
        let data = {};
        try { data = await response.json(); } catch { data = {}; }
        if (!response.ok) {
            const detail = typeof data.detail === 'string' ? data.detail : 'Có lỗi, bạn thử lại sau ít phút nhé.';
            const error = new Error(detail);
            error.status = response.status;
            throw error;
        }
        return data;
    }

    function safeLink(value) {
        try {
            const url = new URL(value);
            return url.protocol === 'https:' ? url.href : '';
        } catch {
            return '';
        }
    }

    function headline(work) {
        return work.title_vi || work.title_hv || work.title_zh || 'Truyện chưa rõ tên';
    }

    function workMeta(work) {
        const parts = [];
        if (work.title_zh) parts.push(`Tên gốc: ${work.title_zh}`);
        if (work.title_hv && work.title_vi && work.title_hv !== work.title_vi) parts.push(`Hán Việt: ${work.title_hv}`);
        const author = work.author_hv || work.author_zh;
        if (author) parts.push(`Tác giả: ${author}`);
        if (work.chapters_origin) parts.push(`${work.chapters_origin} chương bản gốc`);
        return parts;
    }

    function linkFacts(link) {
        const facts = [];
        if (link.chapters) facts.push(`${link.chapters} chương`);
        if (link.state === 'full') facts.push('Đủ bộ');
        else if (link.chapters_per_week) facts.push(`~${Math.round(link.chapters_per_week)} chương/tuần`);
        if (link.kind === 'human') facts.push('Người dịch');
        else if (link.kind === 'machine') facts.push('Dịch máy');
        else if (link.kind === 'convert') facts.push('Convert');
        return facts;
    }

    function linkRow(link) {
        const row = el('li', 'tt-lk-link');
        const href = safeLink(link.url);
        const main = el(href ? 'a' : 'span', 'tt-lk-link-main');
        if (href) {
            main.href = href;
            main.target = '_blank';
            main.rel = 'nofollow noopener noreferrer';
        }
        const name = el('span', 'tt-lk-link-site', link.site || link.host || 'Trang đọc');
        const title = el('span', 'flex items-center gap-1.5 min-w-0');
        title.append(name);
        if (link.licensed) {
            const badge = el('span', 'tt-tag tt-tag-brand', 'Có bản quyền');
            badge.prepend(icon('shield-check', 'w-3 h-3'));
            title.append(badge);
        }
        const facts = el('span', 'tt-lk-link-facts', linkFacts(link).join(' • ') || (link.host || ''));
        main.append(title, facts);
        if (href) main.append(icon('external-link', 'w-4 h-4 tt-faint tt-lk-link-go'));
        const report = el('button', 'tt-lk-report', 'Link hỏng');
        report.type = 'button';
        report.title = 'Báo trang này không đọc được';
        report.prepend(icon('link-2-off', 'w-3.5 h-3.5'));
        report.addEventListener('click', async () => {
            report.disabled = true;
            try {
                await call(`/api/lookup-links/${encodeURIComponent(link.id)}/report`, { method: 'POST' });
                report.replaceChildren(document.createTextNode('Đã báo, cảm ơn bạn'));
            } catch (error) {
                report.disabled = false;
                toast(error.message, 'error');
            }
        });
        row.append(main, report);
        return row;
    }

    function linkList(links, emptyText) {
        if (!links || !links.length) return el('p', 'text-sm tt-muted', emptyText);
        const list = el('ul', 'tt-lk-links');
        links.forEach(link => list.append(linkRow(link)));
        return list;
    }

    function libraryButton(work) {
        const id = Number(work.novel_id);
        if (!Number.isSafeInteger(id) || id <= 0) return null;
        const link = el('a', 'btn btn-primary btn-sm gap-2', 'Đọc trên Tìm Truyện');
        link.href = `/novel/${id}`;
        link.prepend(icon('book-open'));
        return link;
    }

    function reasonLine(reasons) {
        if (!reasons || !reasons.length) return null;
        const line = el('p', 'tt-lk-why');
        line.append(icon('badge-check', 'w-4 h-4 text-primary flex-shrink-0'), el('span', '', `Vì sao biết: ${reasons.join('; ')}`));
        return line;
    }

    function solvedView(data) {
        const work = data.work || {};
        const card = el('article', 'tt-card p-4 sm:p-5 space-y-4');
        const head = el('div', 'space-y-1.5');
        const badge = el('span', 'tt-tag tt-tag-brand', 'Đã tìm ra');
        head.append(badge, el('h2', 'tt-lk-title', headline(work)));
        const meta = workMeta(work);
        if (meta.length) head.append(el('p', 'text-sm tt-muted', meta.join(' • ')));
        card.append(head);
        const why = reasonLine(data.reasons);
        if (why) card.append(why);
        const own = libraryButton(work);
        if (own) card.append(own);
        const links = el('div', 'space-y-2');
        links.append(el('h3', 'font-bold text-sm', 'Đọc tiếp ở đâu'),
            linkList(data.links, own ? 'Chưa có trang nào khác, bạn đọc ngay trên Tìm Truyện nhé.' : 'Chưa có trang đọc nào còn sống. Mình sẽ tìm thêm.'));
        card.append(links);
        return card;
    }

    function candidateCard(data, work, rank) {
        const card = el('article', 'tt-card p-4 space-y-3');
        const head = el('div', 'space-y-1');
        head.append(el('span', 'tt-tag', `Gợi ý ${rank}`), el('h3', 'tt-lk-title tt-lk-title-sm', headline(work)));
        const meta = workMeta(work);
        if (meta.length) head.append(el('p', 'text-sm tt-muted', meta.join(' • ')));
        card.append(head);
        if (work.reason) card.append(reasonLine([work.reason]));
        if (work.links && work.links.length) card.append(linkList(work.links, ''));
        const actions = el('div', 'flex flex-wrap gap-2');
        const own = libraryButton(work);
        if (own) actions.append(own);
        const pick = el('button', 'btn btn-sm btn-outline border-base-300 gap-2', 'Đúng truyện này');
        pick.type = 'button';
        pick.prepend(icon('check-circle'));
        pick.addEventListener('click', () => choose(data, work.id, pick));
        actions.append(pick);
        card.append(actions);
        return card;
    }

    function candidatesView(data) {
        const wrap = el('div', 'space-y-3');
        const intro = el('div', 'tt-notice text-sm space-y-1');
        intro.append(el('p', 'font-semibold', 'Chưa chắc chắn, đây là các truyện gần nhất.'),
            el('p', 'tt-muted', 'Bạn biết truyện nào đúng thì bấm "Đúng truyện này", người sau sẽ thấy ngay.'));
        wrap.append(intro);
        (data.candidates || []).forEach((work, index) => wrap.append(candidateCard(data, work, index + 1)));
        const none = el('button', 'btn btn-sm btn-ghost', 'Không phải truyện nào ở trên');
        none.type = 'button';
        none.addEventListener('click', () => choose(data, null, none));
        wrap.append(none);
        return wrap;
    }

    async function choose(data, workId, button) {
        button.disabled = true;
        try {
            await call(`/api/lookup/${encodeURIComponent(data.platform)}/${encodeURIComponent(data.video_id)}/choose`,
                { method: 'POST', body: JSON.stringify({ work_id: workId }) });
            toast('Cảm ơn bạn, mình đã ghi lại lựa chọn này.');
            button.replaceChildren(document.createTextNode('Đã ghi lại'));
        } catch (error) {
            button.disabled = false;
            toast(error.message, 'error');
        }
    }

    function messageCard(iconName, title, lines, extra = []) {
        const card = el('article', 'tt-card p-4 sm:p-5 space-y-3');
        const head = el('h2', 'font-bold text-lg flex items-center gap-2');
        head.append(icon(iconName, 'w-5 h-5 text-primary'), el('span', '', title));
        card.append(head);
        lines.forEach(line => card.append(el('p', 'text-sm tt-muted', line)));
        extra.forEach(node => node && card.append(node));
        return card;
    }

    function otherWays() {
        const row = el('div', 'flex flex-wrap gap-2');
        const idea = el('a', 'btn btn-sm btn-outline border-base-300 gap-2', 'Kể lại nội dung để tìm');
        idea.href = '/tim-theo-y-tuong';
        idea.prepend(icon('sparkles'));
        const browse = el('a', 'btn btn-sm btn-ghost', 'Xem truyện theo thể loại');
        browse.href = '/the-loai';
        row.append(idea, browse);
        return row;
    }

    function notifyButton(data) {
        if (!loggedIn) {
            const login = el('button', 'btn btn-sm btn-outline border-base-300 gap-2', 'Đăng nhập để được báo khi tìm ra');
            login.type = 'button';
            login.dataset.action = 'login';
            login.prepend(icon('bell-ring'));
            return login;
        }
        const button = el('button', 'btn btn-sm btn-outline border-base-300 gap-2', 'Báo mình khi tìm ra');
        button.type = 'button';
        button.prepend(icon('bell-ring'));
        button.addEventListener('click', async () => {
            button.disabled = true;
            try {
                await call(`/api/lookup/${encodeURIComponent(data.platform)}/${encodeURIComponent(data.video_id)}/notify`, { method: 'POST' });
                button.replaceChildren(document.createTextNode('Mình sẽ báo bạn'));
            } catch (error) {
                button.disabled = false;
                toast(error.message, 'error');
            }
        });
        return button;
    }

    function queuedView(data) {
        const lines = [];
        if (data.bridge_online) {
            lines.push(data.working ? 'Máy tìm truyện đang xem video này.' : `Video này đang chờ tìm, thứ ${data.position || 1} trong hàng.`);
            lines.push('Thường mất vài phút. Trang này tự cập nhật trong 2 phút, bạn có thể để đó.');
        } else {
            lines.push('Máy tìm truyện đang nghỉ. Khi bật lại, nó sẽ tìm video này trước.');
        }
        const spinner = data.bridge_online ? 'loader' : 'moon-star';
        return messageCard(spinner, 'Video này chưa có sẵn kết quả', lines, [notifyButton(data)]);
    }

    function render(data) {
        current = data;
        if (data.status === 'solved') return show(solvedView(data));
        if (data.status === 'candidates') return show(candidatesView(data));
        if (data.status === 'queued') return show(queuedView(data));
        if (data.status === 'failed') {
            return show(messageCard('alert-triangle', 'Lần này chưa tìm được',
                ['Máy tìm truyện gặp lỗi với video này. Mình sẽ thử lại sau vài giờ.'], [otherWays()]));
        }
        if (data.status === 'not_novel') {
            return show(messageCard('info', 'Video này có vẻ không phải review truyện chữ',
                ['Có thể đây là phim, truyện tranh hoặc video khác. Nếu bạn chắc đây là truyện chữ, kể lại nội dung để mình tìm nhé.'],
                [otherWays()]));
        }
        return show(messageCard('search-x', 'Chưa tìm ra truyện của video này',
            ['Video không nhắc tên truyện và mình chưa khớp được truyện nào. Bạn kể lại vài tình tiết, mình tìm theo nội dung.'],
            [otherWays()]));
    }

    function stopPolling() {
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = null;
    }

    function schedulePoll() {
        stopPolling();
        if (!current || !['queued'].includes(current.status) || Date.now() > pollUntil) return;
        pollTimer = setTimeout(async () => {
            try {
                const data = await call(`/api/lookup/${encodeURIComponent(current.platform)}/${encodeURIComponent(current.video_id)}`);
                render(data);
            } catch {
                // Lỗi mạng tạm thời: thử lại ở lượt sau.
            }
            schedulePoll();
        }, POLL_MS);
    }

    async function lookup(text) {
        stopPolling();
        submit.disabled = true;
        show(messageCard('loader', 'Đang tìm...', ['Mình đang xem link này.']));
        try {
            const data = await call('/api/lookup', { method: 'POST', body: JSON.stringify({ url: text }) });
            render(data);
            pollUntil = Date.now() + POLL_FOR_MS;
            schedulePoll();
        } catch (error) {
            show(messageCard('alert-circle', error.status === 400 ? 'Link này chưa dùng được' : 'Chưa tra được', [error.message]));
        } finally {
            submit.disabled = false;
        }
    }

    form.addEventListener('submit', event => {
        event.preventDefault();
        const text = input.value.trim();
        if (text) lookup(text);
    });

    if (input.value.trim()) lookup(input.value.trim());
})();
