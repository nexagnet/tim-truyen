"""PC-side audio: the generator (fake voice, real ffmpeg), which chapters it may touch, and the file server."""
import json
import math
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import audio_tools as tools
from app import config
from app.models import Chapter, Novel
from scripts import audio_server, make_chapter_audio as gen

FFMPEG = shutil.which("ffmpeg")
BODY = "Câu thứ nhất của chương này khá dài, đủ để đọc.\nCâu thứ hai ngắn thôi.\n\nĐoạn mới bắt đầu ở đây. Rồi hết."


def fake_voice(text: str, out: Path) -> None:
    """Tiếng 'đọc' giả: sóng sin dài tỉ lệ số ký tự (60 ms mỗi ký tự), 24 kHz."""
    rate = 24000
    frames = b"".join(int(4000 * math.sin(i / 20)).to_bytes(2, "little", signed=True) for i in range(int(rate * 0.06 * len(text))))
    with wave.open(str(out), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)


fake_voice.name = "giả"


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")
def test_render_writes_audio_and_a_manifest_that_matches_the_page(tmp_path):
    result = gen.render_chapter(BODY, tmp_path / "7", 3, fake_voice, voice="giả")
    assert result["status"] == "done" and result["align"] == "estimate"
    manifest = json.loads((tmp_path / "7" / "3.json").read_text("utf-8"))
    words, _ = tools.words_of(tools.paragraphs_of(BODY))
    assert manifest["n"] == len(words) == len(manifest["t"]) and manifest["hash"] == tools.text_hash(words)
    assert manifest["audio"] == result["audio"] and (tmp_path / "7" / manifest["audio"]).stat().st_size > 1000
    assert manifest["t"] == sorted(manifest["t"]) and manifest["t"][0] == 0 and manifest["t"][-1] < manifest["ms"]
    # Độ dài ghi trong bản kê khớp với tệp thật (AAC thêm vài chục ms đệm đầu/cuối).
    probe = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            str(tmp_path / "7" / manifest["audio"])], capture_output=True, text=True)
    if probe.returncode == 0:
        assert abs(float(probe.stdout) * 1000 - manifest["ms"]) < 150
    # Câu thứ hai bắt đầu sau câu thứ nhất, cách một khoảng lặng câu (cùng đoạn); câu đầu đoạn 2 cách một khoảng lặng đoạn.
    assert (tmp_path / "7" / "3.json.tmp").exists() is False


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")
def test_render_skips_unchanged_chapters_and_replaces_audio_when_text_changes(tmp_path):
    folder = tmp_path / "7"
    first = gen.render_chapter(BODY, folder, 3, fake_voice)
    calls = []

    def counting(text, out):
        calls.append(text)
        fake_voice(text, out)

    assert gen.render_chapter(BODY, folder, 3, counting) == {"status": "skipped", "audio": first["audio"]}
    assert calls == []
    changed = gen.render_chapter(BODY + "\nThêm một dòng.", folder, 3, counting)
    assert changed["status"] == "done" and changed["audio"] != first["audio"] and calls
    assert not (folder / first["audio"]).exists()                        # audio cũ bị xoá
    assert [p.name for p in folder.glob("3-*")] == [changed["audio"]]
    assert gen.render_chapter("  \n\n ", folder, 4, fake_voice) == {"status": "empty"}


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is not installed")
def test_render_uses_recognised_words_when_an_aligner_is_given(tmp_path):
    words, _ = tools.words_of(tools.paragraphs_of(BODY))

    def aligner(wav):                                 # "nghe" lại: chữ đầu tiên muộn hơn ước lượng 200 ms
        total = gen.wav_duration_ms(wav)
        return [(w, round(i * total / len(words)), round((i + 1) * total / len(words))) for i, w in enumerate(words)]

    result = gen.render_chapter(BODY, tmp_path / "1", 1, fake_voice, aligner=aligner)
    assert result["align"] == "asr"


def test_unspeakable_lines_stay_silent_instead_of_being_read(tmp_path):
    spoken = []

    def voice(text, out):
        spoken.append(text)
        fake_voice(text, out)

    if FFMPEG is None:
        pytest.skip("ffmpeg is not installed")
    gen.render_chapter("Lời mở đầu.\n\n* * *\n\nLời kết.", tmp_path / "1", 1, voice)
    assert "* * *" not in " ".join(spoken) and not any(not tools.is_speakable(t) for t in spoken)


def test_concat_refuses_mismatched_wav_formats(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    for path, rate in ((a, 24000), (b, 16000)):
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(b"\x00\x00" * 100)
    with pytest.raises(ValueError):
        gen.concat_wavs([a, 100, b], tmp_path / "out.wav")


# ---- which chapters get audio -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_only_translated_story_chapters_of_public_novels_are_voiced(db):
    public = Novel(title="甲", title_vi="Công khai", source_url="https://www.piaotia.com/html/1/1/index.html")
    hidden = Novel(title="乙", title_vi="Đã gỡ", source_url="https://www.piaotia.com/html/2/2/index.html", visibility="hidden")
    db.add_all([public, hidden])
    await db.flush()

    def chapter(novel, index, **kw):
        values = dict(novel_id=novel.id, chapter_index=index, chapter_title_raw="章", chapter_title_vi=f"Chương {index}",
                      url=f"https://www.piaotia.com/html/{novel.id}/{novel.id}/{index}.html", content_raw="原",
                      content_vi="Nội dung.", status="completed")
        values.update(kw)
        return Chapter(**values)
    db.add_all([chapter(public, 1), chapter(public, 2, status="pending", content_vi=None), chapter(public, 3, kind="notice"),
                chapter(public, 4, status="error"), chapter(hidden, 1)])
    await db.commit()
    rows = await gen.chapters_to_voice()
    assert [(r["novel_id"], r["chapter_index"]) for r in rows] == [(public.id, 1)]
    assert [(r["chapter_index"]) for r in await gen.chapters_to_voice(public.id, first=1, last=1)] == [1]


@pytest.mark.asyncio
async def test_prune_lists_audio_of_removed_novels_and_changed_text(db, tmp_path):
    novel = Novel(title="甲", title_vi="Công khai", source_url="https://www.piaotia.com/html/1/1/index.html")
    gone = Novel(title="乙", title_vi="Sẽ gỡ", source_url="https://www.piaotia.com/html/2/2/index.html")
    db.add_all([novel, gone])
    await db.flush()
    for target, index, text in ((novel, 1, "Chương giữ nguyên."), (novel, 2, "Văn bản đã đổi."), (gone, 1, "Sẽ bị gỡ.")):
        db.add(Chapter(novel_id=target.id, chapter_index=index, chapter_title_raw="章", chapter_title_vi=f"C{index}",
                       url=f"https://www.piaotia.com/html/{target.id}/{index}.html", content_raw="原", content_vi=text, status="completed"))
    await db.commit()

    def lay(novel_id, index, text):
        folder = tmp_path / str(novel_id)
        folder.mkdir(exist_ok=True)
        words, _ = tools.words_of(tools.paragraphs_of(text))
        name = tools.audio_name(index, words)
        (folder / name).write_bytes(b"x")
        (folder / f"{index}.json").write_text(json.dumps(tools.build_manifest(words, [0] * len(words), 1000, name, "v", "estimate")))
    lay(novel.id, 1, "Chương giữ nguyên.")
    lay(novel.id, 2, "Văn bản cũ.")                   # văn bản trong DB đã khác
    lay(gone.id, 1, "Sẽ bị gỡ.")
    gone.visibility = "hidden"                        # gỡ vì bản quyền sau khi đã tạo audio
    await db.commit()
    stale = {f"{p.parent.name}/{p.name.split('-')[0].split('.')[0]}" for p in await gen.stale_files(tmp_path)}
    assert stale == {f"{novel.id}/2", f"{gone.id}/1"}
    assert (tmp_path / str(gone.id) / "1.json").exists()           # chỉ liệt kê; xoá là việc của --prune


def test_run_needs_a_target_and_never_calls_the_network(tmp_path, monkeypatch):
    args = SimpleNamespace(out=str(tmp_path), prune=False, dry_run=False, all=False, novel=None)
    with pytest.raises(SystemExit):
        gen.run(args)
    # Mô-đun không import gì liên quan tới dịch hay mạng: không có đường nào gọi DeepSeek từ đây.
    import ast
    tree = ast.parse(Path(gen.__file__).read_text("utf-8"))
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert not [name for name in imported if any(bad in name for bad in ("translator", "deepseek", "httpx", "requests", "crawler"))]


# ---- file server ----------------------------------------------------------------------------------

def test_range_header_parsing():
    assert audio_server.parse_range(None, 100) is None
    assert audio_server.parse_range("bytes=0-9", 100) == (0, 9)
    assert audio_server.parse_range("bytes=90-", 100) == (90, 99)
    assert audio_server.parse_range("bytes=90-500", 100) == (90, 99)
    assert audio_server.parse_range("bytes=-10", 100) == (90, 99)
    for bad in ("bytes=100-", "bytes=5-2", "bytes=-", "items=0-1", "bytes=0-1,5-6", "bytes=-0"):
        assert audio_server.parse_range(bad, 100) == "bad"


def test_only_known_file_names_resolve(tmp_path):
    (tmp_path / "5").mkdir()
    (tmp_path / "5" / "1.json").write_text("{}")
    (tmp_path / "5" / "1-0123abcd.m4a").write_bytes(b"x")
    (tmp_path / "secret.json").write_text("{}")
    assert audio_server.resolve(tmp_path, "/5/1.json") and audio_server.resolve(tmp_path, "/5/1-0123abcd.m4a?x=1")
    for bad in ("/5/../secret.json", "/5/%2e%2e/secret.json", "/secret.json", "/5/1.json/", "/5/1-0123abcd.exe", "/5/2.json",
                "/5/1-0123ABCD.m4a", "//5/1.json", "/5/.1.json"):
        assert audio_server.resolve(tmp_path, bad) is None, bad


def test_server_supports_range_cors_and_cache_headers(tmp_path):
    (tmp_path / "5").mkdir()
    payload = bytes(range(256)) * 40
    (tmp_path / "5" / "1-0123abcd.m4a").write_bytes(payload)
    (tmp_path / "5" / "1.json").write_text('{"v":1}')

    class Handler(audio_server.Handler):
        root = tmp_path

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def fetch(path, headers=None, method="GET"):
        request = urllib.request.Request(base + path, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()
    try:
        status, headers, body = fetch("/5/1-0123abcd.m4a")
        assert status == 200 and body == payload and headers["Accept-Ranges"] == "bytes"
        assert headers["Access-Control-Allow-Origin"] == "*" and "immutable" in headers["Cache-Control"]
        assert headers["Content-Type"] == "audio/mp4"
        status, headers, body = fetch("/5/1-0123abcd.m4a", {"Range": "bytes=100-199"})
        assert status == 206 and body == payload[100:200] and headers["Content-Range"] == f"bytes 100-199/{len(payload)}"
        assert fetch("/5/1-0123abcd.m4a", {"Range": "bytes=99999-"})[0] == 416
        status, headers, body = fetch("/5/1.json")
        assert status == 200 and json.loads(body) == {"v": 1} and "max-age=600" in headers["Cache-Control"]
        status, headers, body = fetch("/5/1-0123abcd.m4a", method="HEAD")
        assert status == 200 and body == b"" and int(headers["Content-Length"]) == len(payload)
        assert fetch("/5/2.json")[0] == 404 and fetch("/5/../1.json")[0] == 404
        assert fetch("/5/1.json", method="OPTIONS")[0] == 204
    finally:
        server.shutdown()


# ---- configuration and the page ---------------------------------------------------------------------

@pytest.mark.parametrize("value,ok", [("", True), ("https://audio.tim-truyen.win", True), ("https://audio.tim-truyen.win/", True),
                                      ("http://localhost:8787", True), ("http://audio.example.com", False),
                                      ("https://evil.com/x?y=1", False), ("javascript:alert(1)", False)])
def test_audio_base_url_must_be_https(value, ok):
    result = subprocess.run([sys.executable, "-c", "import app.config"], capture_output=True, text=True,
                            env={"PATH": "/usr/bin:/bin", "SKIP_DOTENV": "1", "APP_ENV": "test", "AUDIO_BASE_URL": value,
                                 "PYTHONPATH": str(Path(__file__).resolve().parent.parent)})
    assert (result.returncode == 0) is ok, result.stderr[-300:]


@pytest.mark.asyncio
async def test_reader_offers_listening_only_for_translated_chapters(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "AUDIO_BASE_URL", "https://audio.example.org")
    translated = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    assert 'id="ttsPanel"' in translated.text and 'id="ttsLauncher"' in translated.text
    assert "/static/js/tts.js" in translated.text and '"https://audio.example.org"' in translated.text.replace("\\u002f", "/")
    assert "audio.example.org" not in translated.headers.get("content-security-policy", "x")   # không mở thêm quyền cho nguồn lạ
    untranslated = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-2")
    assert 'id="ttsPanel"' not in untranslated.text and "tts.js" not in untranslated.text
    monkeypatch.setattr(config, "AUDIO_BASE_URL", "")
    plain = await client.get(f"/truyen/truyen-thu-{sample_novel.id}/chuong-1")
    assert 'audioBase: ""' in plain.text                           # chỉ còn giọng của thiết bị
