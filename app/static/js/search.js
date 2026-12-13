// Search suggestions for every <input data-suggest="panelId"> (header, phone search sheet, home hero).
//
// Every value from the API is written with textContent or a validated image
// URL, never innerHTML: novel titles are untrusted text.
// "Đã dịch x/y" only shows while a novel is still being translated, so the
// box also reads right for stories written in Vietnamese from the start.
(function () {
    function bind(input) {
        const panel = document.getElementById(input.dataset.suggest);
        if (!panel || input.dataset.suggestBound) return;
        input.dataset.suggestBound = '1';
        input.setAttribute('aria-autocomplete', 'list');
        input.setAttribute('aria-controls', panel.id);

        let timer = null;
        let latest = 0;
        let active = -1;

        function links() { return Array.from(panel.querySelectorAll('a')); }
        function hide() {
            panel.replaceChildren();
            panel.hidden = true;
            active = -1;
        }
        function focusRow(index) {
            const rows = links();
            if (!rows.length) return;
            active = (index + rows.length) % rows.length;
            rows.forEach((row, i) => row.toggleAttribute('data-active', i === active));
            rows[active].scrollIntoView({ block: 'nearest' });
        }

        function row(item) {
            const link = ui.element('a', 'tt-suggest-row');
            link.href = typeof item.url === 'string' && item.url.startsWith('/truyen/')
                ? item.url : `/novel/${encodeURIComponent(item.id)}`;

            const cover = ui.safeImageURL(item.cover_url || '');
            const frame = ui.element('span', 'tt-cover w-10 shrink-0');
            if (cover) {
                const image = ui.element('img');
                image.src = cover;
                image.alt = '';
                image.loading = 'lazy';
                image.referrerPolicy = 'no-referrer';
                frame.append(image);
            } else {
                frame.append(ui.element('span', 'tt-cover-fallback', String(item.title || '?').trim().charAt(0)));
            }
            link.append(frame);

            const body = ui.element('span', 'min-w-0 flex-1');
            body.append(ui.element('span', 'block text-sm font-semibold truncate', item.title || ''));
            const meta = [item.author, item.genre].filter(Boolean).join(' · ');
            if (meta) body.append(ui.element('span', 'block text-xs tt-muted truncate', meta));
            const translated = Number(item.translated_chapters) || 0;
            const total = Number(item.total_chapters) || 0;
            const count = total && translated < total
                ? `Đã dịch ${translated.toLocaleString('vi-VN')}/${total.toLocaleString('vi-VN')} chương`
                : `${Math.max(translated, total).toLocaleString('vi-VN')} chương`;
            body.append(ui.element('span', 'block text-xs tt-faint', count));
            link.append(body);
            return link;
        }

        function render(items, term) {
            if (!items.length) {
                panel.replaceChildren(ui.element('p', 'p-4 text-sm tt-muted text-center', 'Không có truyện nào khớp. Bạn thử tên ngắn hơn nhé.'));
            } else {
                const list = ui.element('div', 'divide-y divide-base-300');
                items.forEach(item => list.append(row(item)));
                const all = ui.element('a', 'tt-suggest-all', `Xem tất cả kết quả cho “${term}”`);
                all.href = `/tim-kiem?q=${encodeURIComponent(term)}`;
                panel.replaceChildren(list, all);
            }
            panel.hidden = false;
            active = -1;
        }

        input.addEventListener('input', function () {
            clearTimeout(timer);
            const term = input.value.trim();
            if (term.length < 2) return hide();
            timer = setTimeout(async function () {
                const ticket = ++latest;
                try {
                    const response = await fetch(`/api/novels/search?q=${encodeURIComponent(term)}`);
                    if (!response.ok) return hide();
                    const data = await response.json();
                    // A slower earlier request must not overwrite a newer one.
                    if (ticket !== latest) return;
                    render(Array.isArray(data.results) ? data.results : [], term);
                } catch (error) {
                    hide();
                }
            }, 220);
        });

        input.addEventListener('keydown', event => {
            if (event.key === 'Escape') { hide(); return; }
            if (panel.hidden) return;
            if (event.key === 'ArrowDown') { event.preventDefault(); focusRow(active + 1); }
            else if (event.key === 'ArrowUp') { event.preventDefault(); focusRow(active - 1); }
            else if (event.key === 'Enter' && active >= 0) {
                event.preventDefault();
                window.location.href = links()[active].href;
            }
        });
        document.addEventListener('click', event => {
            if (!panel.contains(event.target) && event.target !== input) hide();
        });
    }

    function bindAll() { document.querySelectorAll('input[data-suggest]').forEach(bind); }
    bindAll();
    document.addEventListener('DOMContentLoaded', bindAll);
})();
