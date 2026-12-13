"""Tạo audio giọng VieNeu cho các chương ĐÃ DỊCH, kèm mốc thời gian từng chữ. Chạy trên PC.

    python -m scripts.make_chapter_audio --novel 12 --from 1 --to 20
    python -m scripts.make_chapter_audio --all --limit 50 --out data/audio
    python -m scripts.make_chapter_audio --prune          # xoá audio của truyện đã gỡ / chương đã đổi

Không gọi DeepSeek, không dịch gì cả: chỉ ĐỌC các chương đã có bản dịch (status completed) của
truyện đang công khai, rồi ghi tệp vào thư mục --out. Không ghi gì vào database. Chương chưa
dịch, truyện đã gỡ vì bản quyền, trang tác giả/ảnh minh hoạ đều bị bỏ qua.

Mỗi chương ra hai tệp (xem app/audio_tools.py). Thư mục --out được phát bởi scripts/audio_server.py
qua Cloudflare Tunnel; xem docs/AUDIO.md. Cần: pip install vieneu, ffmpeg trong PATH; tuỳ chọn
faster-whisper để mốc từng chữ chính xác hơn (--align asr).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Callable, Iterable

from app import audio_tools as tools

SILENT_SENTENCE_MS = 350


class VieNeuSynth:
    """VieNeu-TTS v3 Turbo (Apache-2.0), chạy CPU. Cùng cách gọi với radar (publish/render.py)."""

    name = "vieneu"

    def __init__(self, voice: str | None = None):
        self.voice, self._engine = voice, None

    def __call__(self, text: str, out_wav: Path) -> None:
        if self._engine is None:
            from vieneu import Vieneu          # pip install vieneu
            self._engine = Vieneu()
        kwargs = {"voice": self._engine.get_preset_voice(self.voice)} if self.voice else {}
        self._engine.save(self._engine.infer(text, **kwargs), str(out_wav))


def whisper_aligner(model_name: str = "small") -> Callable[[Path], list[tuple[str, int, int]]]:
    """Nghe lại audio đã ghép để lấy mốc từng chữ (ms). Cần faster-whisper; chạy CPU."""
    holder: dict = {}

    def run(wav: Path):
        if "model" not in holder:
            from faster_whisper import WhisperModel
            holder["model"] = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _ = holder["model"].transcribe(str(wav), language="vi", word_timestamps=True, vad_filter=False)
        return [(w.word, round(w.start * 1000), round(w.end * 1000)) for seg in segments for w in (seg.words or [])]
    return run


def wav_duration_ms(path: Path) -> int:
    with wave.open(str(path), "rb") as handle:
        return round(handle.getnframes() * 1000 / handle.getframerate())


def concat_wavs(parts: list[Path | int], out: Path) -> int:
    """Ghép các tệp wav (cùng định dạng) và khoảng lặng (số ms) thành một tệp. Trả về độ dài ms."""
    params = None
    for part in parts:
        if isinstance(part, Path):
            with wave.open(str(part), "rb") as handle:
                params = handle.getparams()
            break
    if params is None:
        raise ValueError("không có đoạn nào để ghép")
    frames = 0
    with wave.open(str(out), "wb") as target:
        target.setparams(params)
        for part in parts:
            if isinstance(part, int):
                count = round(params.framerate * part / 1000)
                target.writeframes(b"\x00" * count * params.sampwidth * params.nchannels)
                frames += count
                continue
            with wave.open(str(part), "rb") as handle:
                if (handle.getframerate(), handle.getsampwidth(), handle.getnchannels()) != (
                        params.framerate, params.sampwidth, params.nchannels):
                    raise ValueError(f"{part.name}: định dạng wav khác các đoạn trước")
                data = handle.readframes(handle.getnframes())
                target.writeframes(data)
                frames += handle.getnframes()
    return round(frames * 1000 / params.framerate)


def encode(wav: Path, out: Path, bitrate: str = "40k", sample_rate: int = 24000) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("không thấy ffmpeg trong PATH")
    codec = {"m4a": ["-c:a", "aac", "-movflags", "+faststart"], "mp3": ["-c:a", "libmp3lame"]}[out.suffix.lstrip(".")]
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-ar", str(sample_rate),
                    *codec, "-b:a", bitrate, str(out)], check=True)


def render_chapter(body: str, novel_dir: Path, chapter_index: int, synth: Callable[[str, Path], None], *,
                   voice: str = "vieneu", aligner=None, extension: str = "m4a", bitrate: str = "40k",
                   force: bool = False, pause_hook: Callable[[], None] = lambda: None) -> dict:
    """Một chương -> tệp audio + bản kê. Trả về {'status': 'done'|'skipped'|'empty', ...}."""
    paragraphs = tools.paragraphs_of(body)
    words, owner = tools.words_of(paragraphs)
    if not words:
        return {"status": "empty"}
    digest = tools.text_hash(words)
    name = tools.audio_name(chapter_index, words, extension)
    manifest_path = novel_dir / f"{chapter_index}.json"
    if not force and manifest_path.exists() and (novel_dir / name).exists():
        try:
            if json.loads(manifest_path.read_text("utf-8")).get("hash") == digest:
                return {"status": "skipped", "audio": name}
        except (OSError, ValueError):
            pass
    sentences = tools.split_sentences(words, owner)
    novel_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="chapter-audio-") as scratch:
        scratch_dir = Path(scratch)
        pieces: list[Path | int] = []
        durations: list[int] = []
        for number, sentence in enumerate(sentences):
            pause_hook()
            if tools.is_speakable(sentence.text):
                wav = scratch_dir / f"s{number}.wav"
                synth(sentence.text, wav)
                durations.append(wav_duration_ms(wav))
                pieces.append(wav)
            else:                                    # "* * *", "……": không có gì để đọc, chỉ lặng
                durations.append(SILENT_SENTENCE_MS)
                pieces.append(SILENT_SENTENCE_MS)
            pieces.append(tools.PARAGRAPH_PAUSE_MS if sentence.paragraph_end else tools.SENTENCE_PAUSE_MS)
        spans, _ = tools.build_sentence_times(durations, sentences)
        full = scratch_dir / "chapter.wav"
        total_ms = concat_wavs(pieces, full)
        mode = "estimate"
        starts = tools.estimate_starts(words, sentences, spans)
        if aligner is not None:
            heard = aligner(full)
            if heard:
                starts, mode = tools.refine_with_asr(words, sentences, spans, heard), "asr"
        encoded = scratch_dir / name
        encode(full, encoded, bitrate)
        for old in novel_dir.glob(f"{chapter_index}-*.{extension}"):
            if old.name != name:
                old.unlink()
        shutil.move(str(encoded), novel_dir / name)
    manifest = tools.build_manifest(words, starts, total_ms, name, voice, mode)
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, separators=(",", ":")), "utf-8")
    tmp.replace(manifest_path)                       # bản kê ghi sau cùng: có bản kê nghĩa là audio đã đủ
    return {"status": "done", "audio": name, "ms": total_ms, "align": mode, "sentences": len(sentences)}


async def chapters_to_voice(novel_id=None, first=None, last=None, limit=None) -> list[dict]:
    """Chương đã dịch, của truyện công khai, kiểu truyện (không phải lời tác giả / ảnh)."""
    from sqlalchemy import select
    from app import rights
    from app.chapter_text import chapter_body
    from app.database import AsyncSessionLocal
    from app.models import Chapter, Novel

    query = (select(Chapter).join(Novel, Novel.id == Chapter.novel_id)
             .where(rights.readable(), Chapter.status == "completed", Chapter.content_vi.isnot(None),
                    Chapter.kind == "story")
             .order_by(Chapter.novel_id, Chapter.chapter_index))
    if novel_id:
        query = query.where(Chapter.novel_id == novel_id)
    if first:
        query = query.where(Chapter.chapter_index >= first)
    if last:
        query = query.where(Chapter.chapter_index <= last)
    if limit:
        query = query.limit(limit)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(query)).scalars().all()
        return [{"novel_id": c.novel_id, "chapter_index": c.chapter_index, "body": chapter_body(c)} for c in rows]


async def stale_files(out: Path) -> list[Path]:
    """Bản kê (và audio) không còn đúng: truyện đã gỡ, chương mất bản dịch hoặc văn bản đã đổi."""
    from sqlalchemy import select
    from app import rights
    from app.chapter_text import chapter_body
    from app.database import AsyncSessionLocal
    from app.models import Chapter, Novel

    stale: list[Path] = []
    async with AsyncSessionLocal() as db:
        for manifest in sorted(out.glob("*/*.json")):
            try:
                novel_id, chapter_index = int(manifest.parent.name), int(manifest.stem)
                recorded = json.loads(manifest.read_text("utf-8")).get("hash")
            except (ValueError, OSError):
                continue
            row = (await db.execute(select(Chapter, Novel.visibility).join(Novel, Novel.id == Chapter.novel_id).where(
                Chapter.novel_id == novel_id, Chapter.chapter_index == chapter_index))).first()
            current = None
            if row and row[1] == "public" and row[0].status == "completed" and row[0].content_vi:
                current = tools.text_hash(tools.words_of(tools.paragraphs_of(chapter_body(row[0])))[0])
            if current != recorded:
                stale.append(manifest)
                stale.extend(manifest.parent.glob(f"{chapter_index}-*"))
    return stale


def run(args, synth=None, aligner=None, rows: Iterable[dict] | None = None) -> dict:
    out = Path(args.out)
    if args.prune:
        files = asyncio.run(stale_files(out)) if out.exists() else []
        for path in files:
            if not args.dry_run:
                path.unlink(missing_ok=True)
        return {"pruned": [str(p.relative_to(out)) for p in files], "dry_run": args.dry_run}
    if not (args.all or args.novel):
        raise SystemExit("Chọn --novel ID hoặc --all (hoặc --prune).")
    rows = list(rows) if rows is not None else asyncio.run(chapters_to_voice(args.novel, args.first, args.last, args.limit))
    summary = {"done": 0, "skipped": 0, "empty": 0, "failed": []}
    if args.dry_run:
        return {**summary, "would_process": [(r["novel_id"], r["chapter_index"]) for r in rows]}
    synth = synth or VieNeuSynth(args.voice)
    if aligner is None and args.align in ("asr", "auto"):
        try:
            import faster_whisper  # noqa: F401
            aligner = whisper_aligner(args.whisper_model)
        except ImportError:
            if args.align == "asr":
                raise SystemExit("--align asr cần: pip install faster-whisper")
    for row in rows:
        try:
            result = render_chapter(row["body"], out / str(row["novel_id"]), row["chapter_index"], synth,
                                    voice=getattr(synth, "name", "vieneu"), aligner=aligner,
                                    extension=args.format, bitrate=args.bitrate, force=args.force)
        except Exception as error:               # một chương hỏng không làm hỏng cả lô
            summary["failed"].append({"novel_id": row["novel_id"], "chapter": row["chapter_index"], "error": str(error)})
            continue
        summary[result["status"]] += 1
        print(json.dumps({"novel": row["novel_id"], "chapter": row["chapter_index"], **result}, ensure_ascii=False), flush=True)
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--novel", type=int)
    parser.add_argument("--all", action="store_true", help="mọi truyện công khai có chương đã dịch")
    parser.add_argument("--from", dest="first", type=int)
    parser.add_argument("--to", dest="last", type=int)
    parser.add_argument("--limit", type=int, help="tối đa bấy nhiêu chương mỗi lần chạy")
    parser.add_argument("--out", default="data/audio")
    parser.add_argument("--voice", help="tên giọng có sẵn của VieNeu (mặc định: giọng mặc định)")
    parser.add_argument("--format", choices=["m4a", "mp3"], default="m4a")
    parser.add_argument("--bitrate", default="40k")
    parser.add_argument("--align", choices=["auto", "asr", "estimate"], default="auto",
                        help="asr: nghe lại bằng faster-whisper để lấy mốc từng chữ; estimate: chia theo độ dài chữ")
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    result = run(parser.parse_args(argv))
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
