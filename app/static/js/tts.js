/* Nghe đọc truyện: tô từng chữ đang đọc và tự cuộn theo.
 *
 * Hai nguồn giọng, cùng một bộ tô chữ và cuộn:
 *   - "audio": tệp audio VieNeu làm sẵn trên PC (docs/AUDIO.md). Mốc bắt đầu từng chữ nằm trong bản kê
 *     <AUDIO_BASE_URL>/<truyện>/<chương>.json; trình duyệt tự lấy, máy chủ web không tham gia.
 *   - "browser": giọng có sẵn của thiết bị (speechSynthesis), tô theo sự kiện boundary; thiết bị
 *     không có boundary thì tô theo ước lượng thời gian. Dùng khi chưa có audio hoặc PC đang tắt.
 *
 * Trang gốc không bị đổi: chữ chỉ được bọc <span> khi người đọc mở bảng nghe, và nội dung văn bản
 * của từng đoạn giữ nguyên từng ký tự (sao chép, tìm trên trang, SEO không đổi).
 * Dữ liệu truyện là dữ liệu không tin cậy: chỉ dùng textContent / replaceChildren, không innerHTML.
 */
(function (root) {
    'use strict';

    // ===== Phần thuần (không đụng DOM), có test bằng node =====

    var WORD = /(\S+)(\s*)/g;                       // \s của JS: cùng tập ký tự với WHITESPACE trong app/audio_tools.py
    var SENTENCE_END = /[.!?…]+["'”’)\]]*$/;
    var SOFT_BREAK = /[,;:—–]+["'”’)\]]*$/;
    var MAX_SENTENCE_CHARS = 220;
    var MIN_CHUNK_CHARS = 40;
    var TINY_SENTENCE_CHARS = 18;
    var ANCHOR = 0.4;                               // chữ đang đọc nằm ở 40% chiều cao vùng đọc (khoảng giữa, hơi cao)
    var TAU_MS = 130;                               // độ "mượt" của cuộn: càng nhỏ càng bám sát

    function splitSentences(words, owner, maxChars) {
        maxChars = maxChars || MAX_SENTENCE_CHARS;
        var ranges = [], start = 0, length = 0, soft = -1, k;
        for (k = 0; k < words.length; k++) {
            length += words[k].length + 1;
            if (length >= MIN_CHUNK_CHARS && SOFT_BREAK.test(words[k])) soft = k;
            var lastOfParagraph = k + 1 === words.length || owner[k + 1] !== owner[k];
            if (SENTENCE_END.test(words[k]) || lastOfParagraph) {
                ranges.push([start, k + 1]);
                start = k + 1; length = 0; soft = -1;
            } else if (length >= maxChars) {
                var cut = soft >= start ? soft + 1 : (length >= maxChars * 1.4 ? k + 1 : 0);
                if (cut) {
                    ranges.push([start, cut]);
                    start = cut; soft = -1; length = 0;
                    for (var i = start; i <= k; i++) length += words[i].length + 1;
                }
            }
        }
        if (start < words.length) ranges.push([start, words.length]);
        var span = function (a, b) { var n = 0; for (var i = a; i < b; i++) n += words[i].length + 1; return n; };
        var merged = [];
        ranges.forEach(function (range) {
            var last = merged[merged.length - 1];
            if (last && span(last[0], last[1]) < TINY_SENTENCE_CHARS && owner[last[0]] === owner[range[0]]
                && span(last[0], range[1]) <= maxChars) {
                last[1] = range[1];
            } else {
                merged.push([range[0], range[1]]);
            }
        });
        return merged.map(function (range) { return { w0: range[0], w1: range[1] }; });
    }

    /** Chỉ số câu chứa chữ k (câu xếp theo w0 tăng dần). */
    function sentenceOfWord(sentences, k) {
        var lo = 0, hi = sentences.length - 1;
        while (lo < hi) {
            var mid = (lo + hi + 1) >> 1;
            if (sentences[mid].w0 <= k) lo = mid; else hi = mid - 1;
        }
        return lo;
    }

    /** Chữ đang đọc ở mili giây `ms`: chữ cuối cùng có mốc bắt đầu <= ms (chữ 0 trước khi bắt đầu). */
    function wordIndexAtTime(starts, ms) {
        var lo = 0, hi = starts.length - 1;
        if (hi < 0) return -1;
        while (lo < hi) {
            var mid = (lo + hi + 1) >> 1;
            if (starts[mid] <= ms) lo = mid; else hi = mid - 1;
        }
        return lo;
    }

    var AUDIO_NAME = /^\d{1,9}-[0-9a-f]{8}\.(m4a|mp3)$/;
    /** Bản kê hợp lệ cho đúng `wordCount` chữ, hoặc null (sai phiên bản, sai số chữ, mốc lộn xộn, tên tệp lạ). */
    function checkManifest(manifest, wordCount) {
        if (!manifest || manifest.v !== 1 || manifest.n !== wordCount || !Array.isArray(manifest.t)
            || manifest.t.length !== wordCount || typeof manifest.audio !== 'string' || !AUDIO_NAME.test(manifest.audio)
            || !(manifest.ms > 0) || typeof manifest.hash !== 'string') return null;
        var previous = 0;
        for (var i = 0; i < manifest.t.length; i++) {
            var value = manifest.t[i];
            if (typeof value !== 'number' || !isFinite(value) || value < previous) return null;
            previous = value;
        }
        return manifest;
    }

    /** Vị trí cuộn (scrollY) để chữ có tâm ở `centerY` (toạ độ khung nhìn) nằm đúng vị trí neo. */
    function scrollTarget(p) {
        var usable = Math.max(120, p.viewH - p.topInset - p.bottomInset);
        var want = p.topInset + usable * (p.anchor == null ? ANCHOR : p.anchor);
        return Math.min(Math.max(0, p.scrollY + p.centerY - want), Math.max(0, p.maxScroll));
    }

    /** Một bước bám theo mục tiêu: giảm theo hàm mũ (không phụ thuộc tốc độ khung hình), nhảy thẳng nếu quá xa. */
    function followStep(y, target, dtMs, viewH, tau) {
        var d = target - y;
        if (Math.abs(d) < 0.4) return target;
        if (Math.abs(d) > viewH * 3) return target;
        return y + d * (1 - Math.exp(-Math.max(0, dtMs) / (tau || TAU_MS)));
    }

    function isVisible(centerY, p) { return centerY >= p.topInset && centerY <= p.viewH - p.bottomInset; }

    function formatTime(ms) {
        var s = Math.max(0, Math.round(ms / 1000));
        return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
    }

    /** Giọng tốt nhất trong các giọng tiếng Việt: giọng "online/neural" của Edge, rồi Google, rồi còn lại. */
    function rankVoice(voice) {
        var name = (voice.name || '') + ' ' + (voice.voiceURI || '');
        var score = 0;
        if (/online|natural|neural/i.test(name)) score += 4;
        if (/google/i.test(name)) score += 2;
        if (voice.localService === false) score += 1;
        return score;
    }

    var pure = {
        splitSentences: splitSentences, sentenceOfWord: sentenceOfWord, wordIndexAtTime: wordIndexAtTime,
        checkManifest: checkManifest, scrollTarget: scrollTarget, followStep: followStep, isVisible: isVisible,
        formatTime: formatTime, rankVoice: rankVoice, ANCHOR: ANCHOR,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = pure;
    if (typeof window === 'undefined' || !root.document) return;

    // ===== Phần giao diện =====

    var doc = root.document;
    var byId = function (id) { return doc.getElementById(id); };
    var NAV_KEYS = ['PageUp', 'PageDown', 'Home', 'End', ' ', 'ArrowUp', 'ArrowDown'];
    var RATES = [0.75, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];

    function readPrefs() {
        try { return JSON.parse(root.localStorage.getItem('tts_prefs')) || {}; } catch (e) { return {}; }
    }
    function writePrefs(patch) {
        try { root.localStorage.setItem('tts_prefs', JSON.stringify(Object.assign(readPrefs(), patch))); } catch (e) { /* đầy hoặc chế độ riêng tư */ }
    }

    function init(opts) {
        var area = byId('viewModeVi'), panel = byId('ttsPanel'), launcher = byId('ttsLauncher');
        if (!area || !panel || !launcher) return;
        var speech = 'speechSynthesis' in root && 'SpeechSynthesisUtterance' in root ? root.speechSynthesis : null;
        if (!speech && !opts.audioBase) return;               // không có gì để nghe: không hiện nút
        launcher.hidden = false;

        var el = {
            play: byId('ttsPlay'), prev: byId('ttsPrev'), next: byId('ttsNext'), close: byId('ttsClose'), more: byId('ttsMore'),
            status: byId('ttsStatus'), time: byId('ttsTime'), seek: byId('ttsSeek'), voice: byId('ttsVoice'), rate: byId('ttsRate'),
            autoScroll: byId('ttsAutoScroll'), autoNext: byId('ttsAutoNext'), options: byId('ttsOptions'), note: byId('ttsNote'),
            back: byId('ttsReturn'), iconPlay: byId('ttsIconPlay'), iconPause: byId('ttsIconPause'),
        };
        var prefs = readPrefs();
        var S = {
            open: false, wrapped: false, words: [], owner: [], spans: [], sentences: [], cur: -1, sent: -1,
            playing: false, source: null, rate: RATES.indexOf(prefs.rate) >= 0 ? prefs.rate : 1, voiceKey: prefs.voice || '',
            manifest: null, manifestState: 'idle', following: true, autoScroll: prefs.autoScroll !== false,
            autoNext: prefs.autoNext !== false, gen: 0, dragging: false, needsTap: false,
        };
        var reduceMotion = !!(root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches);

        // ---- Bọc từng chữ (lần đầu mở) ----
        function wrap() {
            if (S.wrapped) return;
            var paragraphs = Array.prototype.filter.call(area.children, function (node) {
                return node.tagName === 'P' && !node.classList.contains('tt-empty');
            });
            paragraphs.forEach(function (paragraph, number) {
                var text = paragraph.textContent, nodes = [], lead = text.match(/^\s*/)[0], match;
                if (lead) nodes.push(doc.createTextNode(lead));
                WORD.lastIndex = lead.length;
                while ((match = WORD.exec(text)) !== null) {
                    var span = doc.createElement('span');
                    span.className = 'tts-w';
                    span.textContent = match[0];          // chữ + khoảng trắng theo sau: nội dung đoạn không đổi
                    nodes.push(span);
                    S.spans.push(span);
                    S.words.push(match[1]);
                    S.owner.push(number);
                }
                paragraph.replaceChildren.apply(paragraph, nodes);
            });
            S.sentences = splitSentences(S.words, S.owner);
            S.wrapped = true;
            el.seek.max = String(Math.max(0, S.words.length - 1));
        }

        // ---- Tô chữ ----
        function setSentenceClass(index, on) {
            var sentence = S.sentences[index];
            if (!sentence) return;
            for (var i = sentence.w0; i < sentence.w1; i++) S.spans[i].classList.toggle('tts-sent', on);
        }
        function setCurrent(k) {
            if (k < 0 || k >= S.words.length || k === S.cur) return;
            var sentence = sentenceOfWord(S.sentences, k);
            if (S.cur >= 0) S.spans[S.cur].classList.remove('tts-now');
            if (sentence !== S.sent) {
                setSentenceClass(S.sent, false);
                setSentenceClass(sentence, true);
                S.sent = sentence;
                savePosition();
            }
            S.spans[k].classList.add('tts-now');
            S.cur = k;
            if (!S.dragging) el.seek.value = String(k);
            refreshStatus();
            requestFollow(false);
        }
        function clearHighlight() {
            if (S.cur >= 0) S.spans[S.cur].classList.remove('tts-now');
            setSentenceClass(S.sent, false);
            S.cur = -1;
            S.sent = -1;
        }

        // ---- Cuộn theo chữ đang đọc ----
        var raf = 0, lastTick = 0, expectedY = root.scrollY, snap = false;
        function insets() {
            var bar = doc.querySelector('.tt-reader-top');
            var top = bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0;
            var bottom = S.open ? Math.max(0, root.innerHeight - panel.getBoundingClientRect().top) : 0;
            return { topInset: top, bottomInset: bottom };
        }
        function geometry() {
            var rect = S.spans[S.cur].getBoundingClientRect();
            var edge = insets();
            return {
                centerY: rect.top + rect.height / 2, scrollY: root.scrollY, viewH: root.innerHeight,
                topInset: edge.topInset, bottomInset: edge.bottomInset,
                maxScroll: doc.documentElement.scrollHeight - root.innerHeight,
            };
        }
        function scrollTo(y) {
            root.scrollTo({ top: y, behavior: 'instant' });
            expectedY = root.scrollY;
        }
        function requestFollow(instant) {
            if (instant || reduceMotion) snap = true;
            if (!raf && S.open && S.following && S.autoScroll && S.cur >= 0) {
                lastTick = root.performance.now();
                raf = root.requestAnimationFrame(tick);
            }
        }
        function tick(now) {
            raf = 0;
            if (!S.open || !S.following || !S.autoScroll || S.cur < 0) return;
            if (Math.abs(root.scrollY - expectedY) > 3) { userScrolled(); return; }   // có người cuộn tay giữa hai khung hình
            var g = geometry();
            var target = scrollTarget(g);
            var next = snap ? target : followStep(g.scrollY, target, now - lastTick, g.viewH);
            lastTick = now;
            if (Math.abs(next - g.scrollY) >= 0.5) {
                scrollTo(next);
                raf = root.requestAnimationFrame(tick);
            } else {
                snap = false;
            }
        }
        function resumeFollowing() {
            S.following = true;
            expectedY = root.scrollY;                  // vị trí hiện tại là điểm xuất phát mới, không phải "có người cuộn"
            refreshBack();
        }
        function userScrolled() {
            if (!S.open || !S.following) return;
            S.following = false;
            if (raf) { root.cancelAnimationFrame(raf); raf = 0; }
            refreshBack();
        }
        function refreshBack() { el.back.hidden = !(S.open && !S.following && S.autoScroll && S.cur >= 0); }
        function returnToReading() {
            resumeFollowing();
            if (S.cur < 0) return;
            snap = false;
            requestFollow(false);
        }
        root.addEventListener('scroll', function () {
            if (S.open && S.following && Math.abs(root.scrollY - expectedY) > 3 && !raf) userScrolled();
        }, { passive: true });
        function fromPanel(event) { return panel.contains(event.target) || (event.target.closest && event.target.closest('dialog')); }
        root.addEventListener('wheel', function (event) { if (!event.ctrlKey && !fromPanel(event)) userScrolled(); }, { passive: true });
        root.addEventListener('touchmove', function (event) { if (!fromPanel(event)) userScrolled(); }, { passive: true });
        root.addEventListener('keydown', function (event) {
            var tag = event.target && event.target.tagName;
            if (NAV_KEYS.indexOf(event.key) >= 0 && !['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(tag)) userScrolled();
        });
        el.back.addEventListener('click', returnToReading);
        // Đổi cỡ chữ, độ rộng khổ, xoay màn hình: bố cục đổi nhưng chữ đang đọc phải ở yên chỗ cũ trên màn hình.
        if ('ResizeObserver' in root) new root.ResizeObserver(function () { requestFollow(true); }).observe(area);
        root.addEventListener('resize', function () { requestFollow(true); });

        // ---- Lưu vị trí nghe ----
        var saveTimer = 0;
        function savePosition() {
            root.clearTimeout(saveTimer);
            saveTimer = root.setTimeout(function () {
                try {
                    var all = JSON.parse(root.localStorage.getItem('tts_pos')) || {};
                    all[String(opts.novelId)] = { c: opts.chapterIndex, k: S.cur, at: Date.now() };
                    var keys = Object.keys(all);
                    if (keys.length > 100) keys.sort(function (a, b) { return all[a].at - all[b].at; }).slice(0, keys.length - 100).forEach(function (key) { delete all[key]; });
                    root.localStorage.setItem('tts_pos', JSON.stringify(all));
                } catch (e) { /* bỏ qua */ }
            }, 600);
        }
        function startWord() {
            if (S.cur >= 0) return S.cur;
            if (root.scrollY > 200) {                                  // đang đọc dở giữa chương: nghe từ chỗ đang nhìn
                var top = insets().topInset;
                for (var i = 0; i < S.spans.length; i++) {
                    var rect = S.spans[i].getBoundingClientRect();
                    if (rect.bottom > top + 4) return i;
                }
            }
            try {
                var saved = (JSON.parse(root.localStorage.getItem('tts_pos')) || {})[String(opts.novelId)];
                if (saved && saved.c === opts.chapterIndex && saved.k > 0 && saved.k < S.words.length - 1) return saved.k;
            } catch (e) { /* bỏ qua */ }
            return 0;
        }

        // ---- Giao diện bảng điều khiển ----
        function refreshStatus() {
            if (S.source === 'audio' && S.manifest) {
                el.time.textContent = formatTime(audio.currentTime * 1000) + ' / ' + formatTime(S.manifest.ms);
            } else if (S.sent >= 0) {
                el.time.textContent = 'Câu ' + (S.sent + 1) + '/' + S.sentences.length;
            } else {
                el.time.textContent = '';
            }
        }
        function setStatus(text) { el.status.textContent = text || ''; }
        function refreshPlayButton() {
            el.iconPlay.toggleAttribute('hidden', S.playing);        // <svg> không có thuộc tính .hidden, phải dùng attribute
            el.iconPause.toggleAttribute('hidden', !S.playing);
            el.play.setAttribute('aria-label', S.playing ? 'Tạm dừng' : 'Phát');
            el.play.setAttribute('aria-pressed', String(S.playing));
        }

        // ---- Audio VieNeu ----
        var audio = new root.Audio();
        audio.preload = 'none';
        var audioLoop = 0, startTimer = 0, sawPlaying = false;
        var LEAD_MS = 40;                                              // tô sớm một chút cho bù độ trễ hiển thị

        async function sha16(text) {
            if (!(root.crypto && root.crypto.subtle)) return null;
            var bytes = new root.TextEncoder().encode(text);
            var digest = new Uint8Array(await root.crypto.subtle.digest('SHA-256', bytes));
            return Array.prototype.map.call(digest, function (b) { return b.toString(16).padStart(2, '0'); }).join('').slice(0, 16);
        }
        var manifestPromise = null;
        function loadManifest() {
            if (manifestPromise) return manifestPromise;
            manifestPromise = (async function () {
                if (!opts.audioBase) return null;
                S.manifestState = 'loading';
                var controller = new root.AbortController(), timer = root.setTimeout(function () { controller.abort(); }, 6000);
                try {
                    var response = await root.fetch(opts.audioBase + '/' + opts.novelId + '/' + opts.chapterIndex + '.json',
                        { signal: controller.signal, credentials: 'omit' });
                    if (!response.ok) return null;
                    var manifest = checkManifest(await response.json(), S.words.length);
                    if (!manifest) return null;
                    var hash = await sha16(S.words.join(' '));
                    if (hash && hash !== manifest.hash) return null;   // văn bản đã đổi sau khi tạo audio
                    return manifest;
                } catch (e) {
                    return null;
                } finally {
                    root.clearTimeout(timer);
                }
            })().then(function (manifest) {
                S.manifest = manifest;
                S.manifestState = manifest ? 'ready' : 'none';
                return manifest;
            });
            return manifestPromise;
        }
        function audioTick() {
            audioLoop = 0;
            if (S.source !== 'audio' || audio.paused) return;
            setCurrent(wordIndexAtTime(S.manifest.t, audio.currentTime * 1000 + LEAD_MS));
            refreshStatus();
            audioLoop = root.requestAnimationFrame(audioTick);
        }
        function audioSeek(ms) {
            var apply = function () { audio.currentTime = Math.max(0, ms) / 1000; };
            if (audio.readyState >= 1) apply(); else audio.addEventListener('loadedmetadata', apply, { once: true });
        }
        function prepareAudio() {
            var url = opts.audioBase + '/' + opts.novelId + '/' + S.manifest.audio;
            if (audio.getAttribute('data-src') !== url) {
                audio.setAttribute('data-src', url);
                audio.src = url;
                audio.preload = 'auto';
            }
            audio.playbackRate = S.rate;
            audio.preservesPitch = true;
        }
        audio.addEventListener('playing', function () { sawPlaying = true; root.clearTimeout(startTimer); S.needsTap = false; setStatus(''); });
        audio.addEventListener('seeked', function () {
            if (S.source === 'audio' && S.manifest && audio.paused) { setCurrent(wordIndexAtTime(S.manifest.t, audio.currentTime * 1000)); refreshStatus(); }
        });
        audio.addEventListener('ended', function () { if (S.source === 'audio') finish(); });
        audio.addEventListener('error', function () { if (S.source === 'audio' && S.playing) fallbackToBrowser('Không tải được audio, chuyển sang giọng của thiết bị.'); });
        function playAudio(word, auto) {
            prepareAudio();
            sawPlaying = false;
            audioSeek(S.manifest.t[word]);
            setCurrent(word);
            S.playing = true;
            refreshPlayButton();
            setStatus('Đang tải audio…');
            root.clearTimeout(startTimer);
            startTimer = root.setTimeout(function () {
                if (S.source === 'audio' && S.playing && !sawPlaying) fallbackToBrowser('Audio tải quá lâu, chuyển sang giọng của thiết bị.');
            }, 9000);
            audio.play().then(function () {
                if (!audioLoop) audioLoop = root.requestAnimationFrame(audioTick);
                mediaSession();
            }).catch(function (error) {
                root.clearTimeout(startTimer);
                if (error && error.name === 'NotAllowedError') { S.playing = false; S.needsTap = true; refreshPlayButton(); setStatus('Bấm ▶ để nghe tiếp'); return; }
                if (error && error.name === 'AbortError') return;       // bị lệnh khác ngắt (tua nhanh): bỏ qua
                fallbackToBrowser('Không phát được audio, chuyển sang giọng của thiết bị.');
            });
        }
        function mediaSession() {
            var session = root.navigator.mediaSession;
            if (!session || !root.MediaMetadata) return;
            session.metadata = new root.MediaMetadata({ title: opts.chapterTitle || '', artist: opts.novelTitle || '', album: 'Tìm Truyện' });
            session.setActionHandler('play', function () { toggle(); });
            session.setActionHandler('pause', function () { toggle(); });
            session.setActionHandler('previoustrack', function () { skip(-1); });
            session.setActionHandler('nexttrack', function () { skip(1); });
        }

        // ---- Giọng của thiết bị ----
        var viVoices = [];
        function refreshVoices() {
            viVoices = speech ? speech.getVoices().filter(function (v) { return /^vi([-_]|$)/i.test(v.lang); })
                .sort(function (a, b) { return rankVoice(b) - rankVoice(a); }) : [];
            var options = [];
            if (S.manifest) options.push(['audio', 'VieNeu (giọng AI)']);
            viVoices.forEach(function (v) { options.push(['v:' + v.voiceURI, 'Thiết bị: ' + v.name]); });
            if (speech && !viVoices.length) options.push(['v:', 'Thiết bị: giọng mặc định']);
            var nodes = options.map(function (option) {
                var node = doc.createElement('option');
                node.value = option[0];
                node.textContent = option[1];
                return node;
            });
            el.voice.replaceChildren.apply(el.voice, nodes);
            var keys = options.map(function (o) { return o[0]; });
            if (keys.indexOf(S.voiceKey) < 0) S.voiceKey = keys[0] || '';
            el.voice.value = S.voiceKey;
            S.source = S.voiceKey === 'audio' ? 'audio' : (speech ? 'browser' : null);
            var notes = [];
            if (S.manifestState === 'none' && opts.audioBase) notes.push('Chương này chưa có audio VieNeu, đang dùng giọng của thiết bị.');
            if (speech && !viVoices.length && S.source !== 'audio') notes.push('Thiết bị chưa có giọng tiếng Việt. Windows: Cài đặt > Giọng nói > Thêm giọng. Android: cài Google Text-to-speech, tải tiếng Việt. iPhone/Mac: Trợ năng > Nội dung đọc to > Giọng nói.');
            el.note.textContent = notes.join(' ');
        }
        if (speech && speech.addEventListener) speech.addEventListener('voiceschanged', function () { if (S.open) refreshVoices(); });

        var utterGen = 0, estimateLoop = 0, wakeLock = null;
        var CHARS_PER_SECOND = Number(prefs.cps) > 5 ? Number(prefs.cps) : 15;
        function sentenceText(index) { var s = S.sentences[index]; return S.words.slice(s.w0, s.w1).join(' '); }
        function speakSentence(index, gen) {
            if (index >= S.sentences.length) { finish(); return; }
            var sentence = S.sentences[index], text = sentenceText(index), offsets = [], total = 0;
            for (var i = sentence.w0; i < sentence.w1; i++) { offsets.push(total); total += S.words[i].length + 1; }
            var utterance = new root.SpeechSynthesisUtterance(text);
            var voice = viVoices.filter(function (v) { return 'v:' + v.voiceURI === S.voiceKey; })[0];
            utterance.lang = voice ? voice.lang : 'vi-VN';
            if (voice) utterance.voice = voice;
            utterance.rate = S.rate;
            var sawBoundary = false, began = 0, estimateTimer = 0;
            var wordAt = function (charIndex) {
                var lo = 0, hi = offsets.length - 1;
                while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (offsets[mid] <= charIndex) lo = mid; else hi = mid - 1; }
                return sentence.w0 + lo;
            };
            setCurrent(sentence.w0);
            utterance.onstart = function () {
                if (gen !== utterGen) return;
                began = root.performance.now();
                S.needsTap = false;
                setStatus('');
                estimateTimer = root.setTimeout(function () {         // sau 0,7 giây vẫn chưa có boundary: thiết bị không gửi, tô theo ước lượng
                    if (gen !== utterGen || sawBoundary) return;
                    var weights = [], sum = 0;
                    for (var j = sentence.w0; j < sentence.w1; j++) { var w = Math.max(1, S.words[j].length) + (SENTENCE_END.test(S.words[j]) ? 4 : SOFT_BREAK.test(S.words[j]) ? 2 : 0); weights.push(w); sum += w; }
                    var duration = Math.max(600, total / (CHARS_PER_SECOND * S.rate) * 1000);
                    var step = function () {
                        estimateLoop = 0;
                        if (gen !== utterGen || sawBoundary || !S.playing) return;
                        var progress = (root.performance.now() - began) / duration * sum, acc = 0, pick = 0;
                        for (var n = 0; n < weights.length; n++) { if (progress >= acc) pick = n; acc += weights[n]; }
                        setCurrent(sentence.w0 + pick);
                        estimateLoop = root.requestAnimationFrame(step);
                    };
                    estimateLoop = root.requestAnimationFrame(step);
                }, 700);
            };
            utterance.onboundary = function (event) {
                if (gen !== utterGen || (event.name && event.name !== 'word')) return;
                sawBoundary = true;
                setCurrent(wordAt(event.charIndex || 0));
            };
            utterance.onend = function () {
                root.clearTimeout(estimateTimer);
                if (gen !== utterGen) return;
                if (!sawBoundary && began) {                          // học tốc độ thật của giọng này để ước lượng lần sau chuẩn hơn
                    var seconds = (root.performance.now() - began) / 1000;
                    if (seconds > 0.4) { CHARS_PER_SECOND = (CHARS_PER_SECOND + total / (seconds * S.rate)) / 2; writePrefs({ cps: CHARS_PER_SECOND }); }
                }
                setCurrent(sentence.w1 - 1);
                S.browserSentence = index + 1;
                speakSentence(index + 1, gen);
            };
            utterance.onerror = function (event) {
                root.clearTimeout(estimateTimer);
                if (gen !== utterGen) return;
                if (event.error === 'canceled' || event.error === 'interrupted') return;
                S.playing = false;
                refreshPlayButton();
                if (event.error === 'not-allowed') { S.needsTap = true; setStatus('Bấm ▶ để nghe tiếp'); return; }
                setStatus('Thiết bị không đọc được: ' + (event.error || 'lỗi không rõ'));
            };
            speech.speak(utterance);
        }
        function playBrowser(word) {
            speech.cancel();
            utterGen += 1;
            S.browserSentence = sentenceOfWord(S.sentences, word);
            S.playing = true;
            refreshPlayButton();
            holdScreen();
            speech.resume();
            speakSentence(S.browserSentence, utterGen);
            var gen = utterGen;
            root.setTimeout(function () {                              // trình duyệt chặn đọc tự động (chưa có thao tác người dùng)
                if (gen === utterGen && S.playing && S.source === 'browser' && !speech.speaking && !speech.pending) {
                    S.playing = false; S.needsTap = true; refreshPlayButton(); setStatus('Bấm ▶ để nghe tiếp');
                }
            }, 2500);
        }
        function holdScreen() {
            if (!root.navigator.wakeLock || wakeLock) return;
            root.navigator.wakeLock.request('screen').then(function (lock) { wakeLock = lock; lock.addEventListener('release', function () { wakeLock = null; }); }).catch(function () { /* không bắt buộc */ });
        }
        function releaseScreen() { if (wakeLock) { wakeLock.release().catch(function () { /* bỏ qua */ }); wakeLock = null; } }

        // ---- Điều khiển chung ----
        function halt() {                                              // dừng phát, giữ nguyên vị trí và tô sáng
            S.playing = false;
            utterGen += 1;
            root.clearTimeout(startTimer);
            if (speech) speech.cancel();
            if (!audio.paused) audio.pause();
            if (audioLoop) { root.cancelAnimationFrame(audioLoop); audioLoop = 0; }
            if (estimateLoop) { root.cancelAnimationFrame(estimateLoop); estimateLoop = 0; }
            releaseScreen();
            refreshPlayButton();
        }
        function startAt(word, auto) {
            if (!S.source) { setStatus('Thiết bị này không hỗ trợ đọc thành tiếng.'); return; }
            halt();
            resumeFollowing();
            if (S.source === 'audio' && S.manifest) playAudio(word, auto);
            else playBrowser(S.sentences[sentenceOfWord(S.sentences, word)].w0);
            requestFollow(true);
        }
        function toggle() {
            if (!S.wrapped) return;
            if (S.playing) { halt(); return; }
            var word = startWord();
            if (S.source === 'audio' && S.manifest && S.cur >= 0 && !audio.ended && audio.readyState >= 1) {   // tiếp tục đúng chỗ dừng
                resumeFollowing(); sawPlaying = false; S.playing = true; refreshPlayButton(); audio.playbackRate = S.rate;
                audio.play().then(function () { if (!audioLoop) audioLoop = root.requestAnimationFrame(audioTick); }).catch(function () { startAt(word); });
                requestFollow(false);
                return;
            }
            startAt(word);
        }
        function skip(direction) {
            if (!S.wrapped || !S.sentences.length) return;
            var current = S.sent >= 0 ? S.sent : 0;
            var sentence = S.sentences[current];
            var target = direction < 0 ? (S.cur - sentence.w0 > 2 ? current : Math.max(0, current - 1)) : Math.min(S.sentences.length - 1, current + 1);
            seekTo(S.sentences[target].w0, true);
        }
        function seekTo(word, exact) {
            if (!S.wrapped) return;
            word = Math.min(S.words.length - 1, Math.max(0, word));
            var resume = S.playing;
            resumeFollowing();
            if (S.source === 'audio' && S.manifest) {
                prepareAudio();
                audioSeek(S.manifest.t[exact === true ? word : S.sentences[sentenceOfWord(S.sentences, word)].w0]);
                setCurrent(word);
                if (resume && audio.paused) audio.play().catch(function () { /* hiện nút phát */ });
                else if (resume && !audioLoop) audioLoop = root.requestAnimationFrame(audioTick);
            } else if (resume) {
                playBrowser(S.sentences[sentenceOfWord(S.sentences, word)].w0);
            } else {
                setCurrent(S.sentences[sentenceOfWord(S.sentences, word)].w0);
            }
            requestFollow(true);
        }
        function fallbackToBrowser(message) {
            if (!speech) { halt(); setStatus('Không phát được audio.'); return; }
            var word = S.cur >= 0 ? S.cur : 0;
            S.voiceKey = (viVoices[0] ? 'v:' + viVoices[0].voiceURI : 'v:');
            S.source = 'browser';
            S.manifest = null;
            S.manifestState = 'none';
            halt();
            refreshVoices();
            el.note.textContent = message + ' ' + el.note.textContent;
            playBrowser(S.sentences[sentenceOfWord(S.sentences, word)].w0);
        }
        function finish() {
            halt();
            setStatus('Hết chương.');
            if (S.autoNext && opts.nextUrl) {
                try { root.sessionStorage.setItem('tts_autoplay', String(Date.now())); } catch (e) { /* bỏ qua */ }
                root.location.href = opts.nextUrl;
            }
        }

        // ---- Mở / đóng bảng ----
        async function open(autoStart) {
            if (S.open) return;
            wrap();
            if (!S.words.length) return;
            S.open = true;
            writePrefs({ used: true });
            panel.hidden = false;
            doc.body.dataset.tts = 'on';
            launcher.setAttribute('aria-pressed', 'true');
            if (opts.audioBase) setStatus('Đang kiểm tra audio VieNeu…');
            await loadManifest();
            if (!S.open) return;                                       // người đọc đã đóng bảng trong lúc chờ
            refreshVoices();
            setStatus('');
            refreshPlayButton();
            refreshBack();
            if (autoStart) startAt(startWord(), true);
        }
        function closePanel() {
            halt();
            clearHighlight();
            S.open = false;
            panel.hidden = true;
            delete doc.body.dataset.tts;
            launcher.setAttribute('aria-pressed', 'false');
            if (raf) { root.cancelAnimationFrame(raf); raf = 0; }
        }

        // ---- Nối sự kiện ----
        el.play.addEventListener('click', toggle);
        el.prev.addEventListener('click', function () { skip(-1); });
        el.next.addEventListener('click', function () { skip(1); });
        el.close.addEventListener('click', closePanel);
        el.more.addEventListener('click', function () {
            el.options.hidden = !el.options.hidden;
            el.more.setAttribute('aria-expanded', String(!el.options.hidden));
        });
        el.seek.addEventListener('input', function () { S.dragging = true; setStatus('Tua tới chữ ' + (Number(el.seek.value) + 1) + '/' + S.words.length); });
        el.seek.addEventListener('change', function () { S.dragging = false; setStatus(''); seekTo(Number(el.seek.value), false); });
        el.voice.addEventListener('change', function () {
            var resumeAt = S.cur, was = S.playing;
            S.voiceKey = el.voice.value;
            S.source = S.voiceKey === 'audio' ? 'audio' : 'browser';
            writePrefs({ voice: S.voiceKey });
            halt();
            refreshVoices();
            if (was && resumeAt >= 0) startAt(resumeAt);
        });
        RATES.forEach(function (rate) {
            var node = doc.createElement('option');
            node.value = String(rate);
            node.textContent = rate + 'x';
            el.rate.appendChild(node);
        });
        el.rate.value = String(S.rate);
        el.rate.addEventListener('change', function () {
            S.rate = Number(el.rate.value) || 1;
            writePrefs({ rate: S.rate });
            if (S.source === 'audio') { audio.playbackRate = S.rate; }          // audio đổi tốc độ ngay, không gián đoạn
            else if (S.playing && S.cur >= 0) playBrowser(S.sentences[sentenceOfWord(S.sentences, S.cur)].w0);
        });
        el.autoScroll.checked = S.autoScroll;
        el.autoScroll.addEventListener('change', function () {
            S.autoScroll = el.autoScroll.checked;
            writePrefs({ autoScroll: S.autoScroll });
            if (S.autoScroll) returnToReading(); else { if (raf) { root.cancelAnimationFrame(raf); raf = 0; } refreshBack(); }
        });
        el.autoNext.checked = S.autoNext;
        el.autoNext.addEventListener('change', function () { S.autoNext = el.autoNext.checked; writePrefs({ autoNext: S.autoNext }); });
        // Chạm vào một chữ khi đang nghe: nhảy tới đó (bắt ở pha capture để không làm ẩn/hiện thanh điều khiển).
        area.addEventListener('click', function (event) {
            if (!S.open) return;
            var span = event.target.closest && event.target.closest('.tts-w');
            if (!span || String(root.getSelection ? root.getSelection() : '')) return;
            event.stopPropagation();
            var index = S.spans.indexOf(span);
            if (index >= 0) { var was = S.playing; seekTo(index, true); if (!was) startAt(index); }
        }, true);
        launcher.addEventListener('click', function () {
            if (S.open) { closePanel(); return; }
            open(true);
        });
        root.addEventListener('pagehide', function () { halt(); });

        // Tự chuyển chương: trang mới mở ra và thử phát luôn (trình duyệt có thể chặn; khi đó hiện nút ▶).
        var flagged = null;
        try { flagged = root.sessionStorage.getItem('tts_autoplay'); root.sessionStorage.removeItem('tts_autoplay'); } catch (e) { /* bỏ qua */ }
        if (flagged && Date.now() - Number(flagged) < 60000) {
            root.scrollTo({ top: 0, behavior: 'instant' });
            open(false).then(function () { if (S.open) startAt(0, true); });
        }

        // Người đã từng dùng: lấy sẵn bản kê lúc rảnh để lần bấm sau phát ngay (iOS bắt buộc phát trong chính lần chạm).
        if (prefs.used && opts.audioBase && !flagged) {
            var warm = function () { wrap(); loadManifest(); };
            if (root.requestIdleCallback) root.requestIdleCallback(warm, { timeout: 2500 }); else root.setTimeout(warm, 1200);
        }

        // Cho test trình duyệt và kiểm tra thủ công.
        root.ttsDebug = { state: S, audio: audio, setCurrent: setCurrent };
    }

    root.ttsReader = { init: init };
}(typeof window !== 'undefined' ? window : globalThis));
