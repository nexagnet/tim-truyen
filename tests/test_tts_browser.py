"""Nghe đọc truyện trong trình duyệt thật (Chromium): tô đúng chữ, cuộn mượt, tua, tạm dừng, đổi tốc độ,
cuộn tay, đổi cỡ chữ, và giọng của thiết bị khi chưa có audio.

Máy chủ là chính ứng dụng (uvicorn trong tiến trình test). Audio là sóng sin tạo tại chỗ và được phát qua
page.route, nên không cần PC, VieNeu hay mạng. Bỏ qua khi máy không có Chromium của Playwright.
"""
import asyncio
import io
import json
import socket
import wave

import pytest
import pytest_asyncio

from app import audio_tools as tools
from app import config
from app.models import Chapter, Novel

async_playwright = pytest.importorskip("playwright.async_api").async_playwright

AUDIO_HOST = "https://audio.test"
WORDS_PER_SENTENCE = 11
SENTENCES_PER_PARAGRAPH = 3
PARAGRAPHS = 36
SECONDS_PER_WORD = 0.25                 # 4 chữ mỗi giây, như giọng đọc thật


def story_text() -> str:
    paragraphs = []
    for p in range(PARAGRAPHS):
        sentences = []
        for s in range(SENTENCES_PER_PARAGRAPH):
            words = [f"từ{p}x{s}x{w}" for w in range(WORDS_PER_SENTENCE - 1)]
            sentences.append(" ".join(words) + f" hết{p}x{s}.")
        paragraphs.append(" ".join(sentences))
    paragraphs.append("Xin\u00a0chào   các\tbạn\u3000ơi… \u201cCó thật không?\u201d  Thật đấy.")   # nhiều loại khoảng trắng
    return "\n\n".join(paragraphs)


def sine_wav(seconds: float, rate: int = 4000) -> bytes:
    import math
    frames = b"".join(int(6000 * math.sin(i / 8)).to_bytes(2, "little", signed=True) for i in range(int(seconds * rate)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(frames)
    return buffer.getvalue()


@pytest_asyncio.fixture
async def site(db):
    import uvicorn
    from app.main import app

    novel = Novel(title="测试", title_vi="Truyện nghe thử", source_url="https://www.piaotia.com/html/9/9/index.html",
                  total_chapters=2, translated_chapters=2)
    db.add(novel)
    await db.flush()
    text = story_text()
    db.add_all([
        Chapter(novel_id=novel.id, chapter_index=1, chapter_title_raw="一", chapter_title_vi="Chương 1",
                url="https://www.piaotia.com/html/9/9/1.html", content_raw="原", content_vi=text, status="completed"),
        Chapter(novel_id=novel.id, chapter_index=2, chapter_title_raw="二", chapter_title_vi="Chương 2",
                url="https://www.piaotia.com/html/9/9/2.html", content_raw="原", content_vi="Chương hai ngắn.", status="completed"),
    ])
    await db.commit()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    yield {"base": f"http://127.0.0.1:{port}", "novel": novel.id, "text": text}
    server.should_exit = True
    await task


def manifest_for(text: str, novel_id: int) -> tuple[dict, bytes]:
    words, _ = tools.words_of(tools.paragraphs_of(text))
    starts = [round(i * SECONDS_PER_WORD * 1000) for i in range(len(words))]
    seconds = len(words) * SECONDS_PER_WORD
    name = f"1-{tools.text_hash(words)[:8]}.m4a"
    return tools.build_manifest(words, starts, round(seconds * 1000), name, "test", "estimate"), sine_wav(seconds)


FAKE_SPEECH = """
(() => {
  const voice = { name: 'Giọng thử', lang: 'vi-VN', voiceURI: 'fake-vi', localService: true, default: true };
  let current = null, timers = [];
  const clear = () => { timers.forEach(clearTimeout); timers = []; };
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; this.rate = 1; } };
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: {
    speaking: false, pending: false, paused: false,
    getVoices: () => [voice],
    addEventListener() {}, resume() {},
    cancel() { clear(); const old = current; current = null; this.speaking = false; if (old && old.onerror) old.onerror({ error: 'interrupted' }); },
    speak(u) {
      current = u; this.speaking = true;
      const words = [...u.text.matchAll(/\\S+/g)];
      timers.push(setTimeout(() => u.onstart && u.onstart({}), 20));
      words.forEach((m, i) => timers.push(setTimeout(() => u.onboundary && u.onboundary({ name: 'word', charIndex: m.index }), 40 + i * 120)));
      timers.push(setTimeout(() => { this.speaking = false; current = null; u.onend && u.onend({}); }, 60 + words.length * 120));
    },
  } });
})();
"""


def chromium_candidates():
    import glob
    import os
    yield None                                                        # Chromium mà phiên bản Playwright này tự tìm
    yield os.environ.get("CHROMIUM_PATH")
    yield from sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"), reverse=True)


@pytest_asyncio.fixture
async def browser():
    async with async_playwright() as pw:
        last_error = None
        for path in chromium_candidates():
            if path is None and last_error is not None:
                continue
            try:
                options = {"args": ["--autoplay-policy=no-user-gesture-required"]}
                if path:
                    options["executable_path"] = path
                chromium = await pw.chromium.launch(**options)
                break
            except Exception as error:
                last_error = error
        else:
            pytest.skip(f"không mở được Chromium: {last_error}")
        yield chromium
        await chromium.close()


async def open_reader(browser, site, *, audio: bool, mobile: bool, fake_speech: bool = False):
    context = await browser.new_context(viewport={"width": 390, "height": 800} if mobile else {"width": 1280, "height": 800},
                                        has_touch=mobile)
    page = await context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    if fake_speech:
        await page.add_init_script(FAKE_SPEECH)
    manifest, wav = manifest_for(site["text"], site["novel"])

    async def serve_audio(route):
        request = route.request
        if request.url.endswith("/1.json") and audio:
            await route.fulfill(status=200, content_type="application/json", body=json.dumps(manifest),
                                headers={"Access-Control-Allow-Origin": "*"})
        elif request.url.endswith(manifest["audio"]) and audio:
            header = request.headers.get("range")
            total = len(wav)
            if header:
                start, _, end = header.replace("bytes=", "").partition("-")
                start, end = int(start or 0), int(end) if end else total - 1
                await route.fulfill(status=206, content_type="audio/wav", body=wav[start:end + 1], headers={
                    "Content-Range": f"bytes {start}-{end}/{total}", "Accept-Ranges": "bytes", "Access-Control-Allow-Origin": "*"})
            else:
                await route.fulfill(status=200, content_type="audio/wav", body=wav, headers={
                    "Accept-Ranges": "bytes", "Access-Control-Allow-Origin": "*"})
        else:
            await route.fulfill(status=404, body="", headers={"Access-Control-Allow-Origin": "*"})

    await page.route(f"{AUDIO_HOST}/**", serve_audio)
    await page.goto(f"{site['base']}/truyen/truyen-nghe-thu-{site['novel']}/chuong-1")
    return page, errors, manifest


STATE = "(() => { const s = ttsDebug.state; const r = s.spans[s.cur] ? s.spans[s.cur].getBoundingClientRect() : null;" \
        " const bar = document.querySelector('.tt-reader-top').getBoundingClientRect().bottom;" \
        " const panel = document.getElementById('ttsPanel').getBoundingClientRect().top;" \
        " return { cur: s.cur, playing: s.playing, following: s.following, source: s.source, y: scrollY," \
        " paused: ttsDebug.audio.paused, time: ttsDebug.audio.currentTime, rate: ttsDebug.audio.playbackRate," \
        " center: r ? r.top + r.height / 2 : null, top: bar, bottom: panel, viewH: innerHeight," \
        " now: document.querySelectorAll('.tts-now').length, back: !document.getElementById('ttsReturn').hidden }; })()"

# Ghi lại scrollY ở MỖI khung hình để đo độ giật.
RECORD_FRAMES = "window.__frames = []; (function f(){ __frames.push(scrollY); requestAnimationFrame(f); })();"


def index_at(manifest, seconds):
    starts = manifest["t"]
    lo = 0
    for i, value in enumerate(starts):
        if value <= seconds * 1000:
            lo = i
    return lo


async def wait_for_word_in_band(page, timeout=4000):
    await page.wait_for_function(
        "() => { const s = ttsDebug.state; if (s.cur < 0) return false; const r = s.spans[s.cur].getBoundingClientRect();"
        " const top = document.querySelector('.tt-reader-top').getBoundingClientRect().bottom;"
        " const bottom = document.getElementById('ttsPanel').getBoundingClientRect().top;"
        " const c = r.top + r.height / 2; return c >= top && c <= bottom; }", timeout=timeout)


@pytest.mark.asyncio
@pytest.mark.parametrize("mobile", [True, False], ids=["dien-thoai", "may-tinh"])
async def test_audio_highlight_scroll_seek_pause_rate(browser, site, mobile, monkeypatch):
    monkeypatch.setattr(config, "AUDIO_BASE_URL", AUDIO_HOST)
    page, errors, manifest = await open_reader(browser, site, audio=True, mobile=mobile)
    await page.evaluate(RECORD_FRAMES)
    await page.click("#ttsLauncher")
    await page.wait_for_function("() => window.ttsDebug && ttsDebug.state.playing && !ttsDebug.audio.paused", timeout=8000)
    assert (await page.evaluate(STATE))["source"] == "audio"
    icons = "(() => [ttsIconPlay, ttsIconPause].map(i => getComputedStyle(i).display !== 'none'))()"
    assert await page.evaluate(icons) == [False, True]          # đang phát: hiện nút tạm dừng

    # 1) Chữ được tô khớp với tiếng, luôn nằm trong vùng nhìn thấy, trong vòng 6 giây phát.
    mismatches, outside = 0, 0
    for _ in range(40):
        await page.wait_for_timeout(150)
        state = await page.evaluate(STATE)
        expected = index_at(manifest, state["time"] + 0.04)
        if abs(state["cur"] - expected) > 1:
            mismatches += 1
        assert state["now"] == 1
        if not (state["top"] <= state["center"] <= state["bottom"]):
            outside += 1
    assert mismatches == 0
    assert outside <= 2                      # khung hình đầu tiên có thể đang chờ cuộn tới

    # 2) Cuộn mượt: không khung hình nào nhảy quá nửa dòng chữ đầy đủ (dòng cao ~ 38px).
    frames = await page.evaluate("__frames")
    steps = [abs(b - a) for a, b in zip(frames, frames[1:])]
    assert max(steps) < 30, f"cuộn giật: bước lớn nhất {max(steps):.1f}px"

    # 3) Tạm dừng giữ nguyên chữ và vị trí; phát tiếp đi tiếp từ đúng chỗ đó.
    await page.click("#ttsPlay")
    await page.wait_for_function("() => ttsDebug.audio.paused")
    assert await page.evaluate(icons) == [True, False]          # đang dừng: hiện nút phát
    await page.wait_for_timeout(800)                  # cho đoạn trượt dở dang kết thúc
    paused = await page.evaluate(STATE)
    await page.wait_for_timeout(500)
    still = await page.evaluate(STATE)
    assert (still["cur"], round(still["y"])) == (paused["cur"], round(paused["y"]))
    await page.click("#ttsPlay")
    await page.wait_for_function("() => !ttsDebug.audio.paused")
    resumed = await page.evaluate(STATE)
    assert abs(resumed["time"] - paused["time"]) < 0.6

    # 4) Đổi tốc độ: audio đổi ngay, chữ vẫn theo kịp (không đứt quãng).
    await page.click("#ttsMore")
    await page.select_option("#ttsRate", "1.5")
    await page.wait_for_timeout(200)
    before = await page.evaluate(STATE)
    assert before["rate"] == 1.5 and not before["paused"]
    await page.wait_for_timeout(1000)
    after = await page.evaluate(STATE)
    assert 1.2 < (after["time"] - before["time"]) < 1.9
    assert abs(after["cur"] - index_at(manifest, after["time"] + 0.04)) <= 1
    await page.select_option("#ttsRate", "1")

    # 5) Chạm vào một chữ ở xa: nhảy tới đúng chữ đó, cả tiếng lẫn tô, rồi cuộn tới đó.
    target = 700
    await page.evaluate(f"document.querySelectorAll('.tts-w')[{target}].scrollIntoView({{block:'center'}})")
    await page.evaluate("ttsDebug.state.following = false")
    await page.click(f".tts-w >> nth={target}")
    await page.wait_for_timeout(300)
    state = await page.evaluate(STATE)
    assert abs(state["cur"] - target) <= 1
    assert abs(state["time"] * 1000 - manifest["t"][target]) < 600
    assert state["following"] is True
    await wait_for_word_in_band(page)

    # 6) Thanh tua.
    await page.evaluate("document.getElementById('ttsSeek').value = 1000; document.getElementById('ttsSeek').dispatchEvent(new Event('change'))")
    await page.wait_for_timeout(400)
    state = await page.evaluate(STATE)
    sentence_start = (1000 // WORDS_PER_SENTENCE) * WORDS_PER_SENTENCE
    assert abs(state["cur"] - sentence_start) <= WORDS_PER_SENTENCE + 2
    await wait_for_word_in_band(page)

    # 7) Người đọc tự cuộn tay: dừng tự cuộn, hiện nút "Về chỗ đang đọc", không giằng co; bấm nút thì về.
    await page.mouse.move(200, 300)
    await page.mouse.wheel(0, -1500)
    await page.wait_for_timeout(300)
    manual = await page.evaluate(STATE)
    assert manual["following"] is False and manual["back"] is True
    await page.wait_for_timeout(1500)
    later = await page.evaluate(STATE)
    assert abs(later["y"] - manual["y"]) < 3, "trang vẫn bị kéo đi dù người đọc đã cuộn tay"
    await page.click("#ttsReturn")
    await wait_for_word_in_band(page)
    state = await page.evaluate(STATE)
    assert state["following"] is True and state["back"] is False

    # 8) Đổi cỡ chữ lúc đang nghe: chữ đang đọc không bị trôi khỏi màn hình.
    await page.click("#ttsPlay")                       # dừng để đo ổn định
    await page.wait_for_function("() => ttsDebug.audio.paused")
    await page.wait_for_timeout(700)
    before = await page.evaluate(STATE)
    await page.evaluate("setFontSize(28)")
    await page.wait_for_timeout(800)
    after = await page.evaluate(STATE)
    assert after["cur"] == before["cur"]
    assert after["top"] <= after["center"] <= after["bottom"]
    assert abs(after["center"] - before["center"]) < 60, "đổi cỡ chữ làm chữ đang đọc nhảy chỗ"
    assert errors == []
    await page.context.close()


@pytest.mark.asyncio
async def test_browser_voice_when_there_is_no_audio(browser, site, monkeypatch):
    monkeypatch.setattr(config, "AUDIO_BASE_URL", AUDIO_HOST)
    page, errors, _ = await open_reader(browser, site, audio=False, mobile=True, fake_speech=True)
    await page.click("#ttsLauncher")
    await page.wait_for_function("() => window.ttsDebug && ttsDebug.state.playing", timeout=5000)
    state = await page.evaluate(STATE)
    assert state["source"] == "browser"
    seen = set()
    for _ in range(30):
        await page.wait_for_timeout(120)
        state = await page.evaluate(STATE)
        seen.add(state["cur"])
        assert state["now"] == 1
    assert len(seen) >= 15                              # đi theo từng chữ qua sự kiện boundary
    await wait_for_word_in_band(page)
    assert (await page.evaluate(STATE))["y"] > 0
    note = await page.inner_text("#ttsNote")
    assert "chưa có audio" in note
    assert errors == []
    await page.context.close()


@pytest.mark.asyncio
async def test_text_is_untouched_and_nothing_loads_until_opened(browser, site, monkeypatch):
    monkeypatch.setattr(config, "AUDIO_BASE_URL", AUDIO_HOST)
    page, errors, _ = await open_reader(browser, site, audio=True, mobile=False)
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    before = await page.evaluate("document.getElementById('viewModeVi').textContent")
    assert await page.evaluate("document.querySelectorAll('.tts-w').length") == 0     # chưa bọc gì khi chưa mở
    assert not any(url.startswith(AUDIO_HOST) for url in requests)
    await page.click("#ttsLauncher")
    await page.wait_for_function("() => ttsDebug.state.wrapped")
    assert await page.evaluate("document.getElementById('viewModeVi').textContent") == before
    # Chữ thứ k trên trang phải đúng là chữ thứ k mà Python đã đánh mốc thời gian (kể cả NBSP, tab, khoảng trắng CJK).
    expected, _ = tools.words_of(tools.paragraphs_of(site["text"]))
    assert await page.evaluate("ttsDebug.state.words") == expected
    await page.click("#ttsClose")
    assert await page.evaluate("document.querySelectorAll('.tts-now, .tts-sent').length") == 0
    assert await page.evaluate("document.body.dataset.tts") is None
    assert errors == []
    await page.context.close()
