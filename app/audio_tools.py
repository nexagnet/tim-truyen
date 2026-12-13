"""Audio sinh sẵn cho chương đã dịch: văn bản chuẩn, câu, mốc thời gian từng chữ.

Chạy OFFLINE trên PC (scripts/make_chapter_audio.py); web không import module này khi phục vụ
trang. Kết quả là hai tệp cho mỗi chương, đặt ở máy phát audio (scripts/audio_server.py, qua
Cloudflare Tunnel + cache), KHÔNG nằm trong Neon và không đi qua Render:

    <novel_id>/<chapter>.json            bản kê: hash văn bản, mốc bắt đầu từng chữ (ms), tên tệp audio
    <novel_id>/<chapter>-<hash8>.m4a     audio (tên theo hash nên cache được lâu)

Trình duyệt tự ghép "chữ thứ k" với mốc thời gian thứ k, nên cả hai phía phải tách chữ GIỐNG HỆT
nhau (WHITESPACE bên dưới khớp `\\s` của JavaScript) và băm cùng một chuỗi.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import unicodedata
from dataclasses import dataclass

MANIFEST_VERSION = 1
MAX_SENTENCE_CHARS = 220
MIN_CHUNK_CHARS = 40              # đoạn cắt ở dấu phẩy phải dài ít nhất chừng này
TINY_SENTENCE_CHARS = 18          # câu quá ngắn ("Ừ.") được gộp vào câu sau cho tiếng đọc liền mạch
SENTENCE_PAUSE_MS = 180
PARAGRAPH_PAUSE_MS = 520
# Đúng tập ký tự trắng của `\s` trong JavaScript (khác str.split() của Python ở \x1c-\x1f, \x85, ﻿).
WHITESPACE = re.compile(r"[\t\n\v\f\r    -     　﻿]+")
SENTENCE_END = re.compile(r"[.!?…]+[\"'”’)\]]*$")
SOFT_BREAK = re.compile(r"[,;:—–]+[\"'”’)\]]*$")
SPOKEN = re.compile(r"[0-9A-Za-zÀ-ɏḀ-ỿ]")


def paragraphs_of(body: str) -> list[str]:
    """Các đoạn đúng như trang đọc hiển thị: mỗi dòng không rỗng là một <p>, đã cắt hai đầu."""
    return [line.strip() for line in body.split("\n") if line.strip()]


def split_words(text: str) -> list[str]:
    return [piece for piece in WHITESPACE.split(text) if piece]


def words_of(paragraphs: list[str]) -> tuple[list[str], list[int]]:
    """(các chữ, đoạn chứa từng chữ). Chữ thứ k ở đây là chữ thứ k trên trang."""
    words: list[str] = []
    owner: list[int] = []
    for number, paragraph in enumerate(paragraphs):
        for word in split_words(paragraph):
            words.append(word)
            owner.append(number)
    return words, owner


def text_hash(words: list[str]) -> str:
    return hashlib.sha256(" ".join(words).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Sentence:
    w0: int                 # chữ đầu (gồm)
    w1: int                 # chữ cuối (không gồm)
    text: str               # chữ đưa cho giọng đọc
    paragraph_end: bool     # sau câu này là hết đoạn


def split_sentences(words: list[str], owner: list[int], max_chars: int = MAX_SENTENCE_CHARS) -> list[Sentence]:
    """Cắt theo dấu câu và hết đoạn; câu quá dài cắt ở dấu phẩy; câu quá ngắn gộp vào câu sau."""
    ranges: list[tuple[int, int]] = []
    start, length, soft = 0, 0, -1          # soft: chữ cuối cùng kết thúc bằng dấu phẩy (đủ xa đầu câu) để cắt nếu câu quá dài
    for k, word in enumerate(words):
        length += len(word) + 1
        if length >= MIN_CHUNK_CHARS and SOFT_BREAK.search(word):
            soft = k
        last_of_paragraph = k + 1 == len(words) or owner[k + 1] != owner[k]
        if SENTENCE_END.search(word) or last_of_paragraph:
            ranges.append((start, k + 1))
            start, length, soft = k + 1, 0, -1
        elif length >= max_chars:
            cut = soft + 1 if soft >= start else (k + 1 if length >= max_chars * 1.4 else 0)
            if cut:
                ranges.append((start, cut))
                start, soft = cut, -1
                length = sum(len(w) + 1 for w in words[start:k + 1])
    if start < len(words):
        ranges.append((start, len(words)))

    merged: list[tuple[int, int]] = []
    for w0, w1 in ranges:
        if merged:
            p0, p1 = merged[-1]
            joined_len = sum(len(w) + 1 for w in words[p0:w1])
            if (sum(len(w) + 1 for w in words[p0:p1]) < TINY_SENTENCE_CHARS and owner[p0] == owner[w0]
                    and joined_len <= max_chars):
                merged[-1] = (p0, w1)
                continue
        merged.append((w0, w1))
    return [Sentence(w0, w1, speech_text(words[w0:w1]), w1 == len(words) or owner[w1] != owner[w1 - 1])
            for w0, w1 in merged]


def speech_text(words: list[str]) -> str:
    """Chữ đưa cho giọng đọc: bỏ ký hiệu markdown mà người nghe không cần."""
    text = " ".join(words)
    text = re.sub(r"[*_`#>«»《》]+", " ", text)
    return " ".join(text.split())


def is_speakable(text: str) -> bool:
    return bool(SPOKEN.search(text))


def build_sentence_times(durations_ms: list[int], sentences: list[Sentence],
                         sentence_pause=SENTENCE_PAUSE_MS, paragraph_pause=PARAGRAPH_PAUSE_MS):
    """Mốc [bắt đầu, kết thúc] của từng câu trong tệp audio đã ghép (kèm khoảng lặng giữa câu/đoạn).

    Trả về (spans, silences) với silences[i] là khoảng lặng chèn SAU câu i.
    """
    spans, silences, cursor = [], [], 0
    for duration, sentence in zip(durations_ms, sentences):
        spans.append((cursor, cursor + duration))
        pause = paragraph_pause if sentence.paragraph_end else sentence_pause
        silences.append(pause)
        cursor += duration + pause
    return spans, silences


def _weight(word: str) -> float:
    core = re.sub(r"[^\w]", "", word, flags=re.UNICODE)
    extra = 4 if SENTENCE_END.search(word) else 2 if SOFT_BREAK.search(word) else 0
    return max(1, len(core)) + extra


def estimate_starts(words: list[str], sentences: list[Sentence], spans: list[tuple[int, int]]) -> list[int]:
    """Mốc bắt đầu từng chữ: đúng theo từng câu (mỗi câu được tổng hợp riêng), trong câu chia theo độ dài chữ."""
    starts = [0] * len(words)
    for sentence, (begin, end) in zip(sentences, spans):
        chunk = words[sentence.w0:sentence.w1]
        weights = [_weight(w) for w in chunk]
        total = sum(weights) or 1
        cursor = 0.0
        for offset, weight in enumerate(weights):
            starts[sentence.w0 + offset] = begin + round((end - begin) * cursor / total)
            cursor += weight
    return monotonic(starts)


def monotonic(values: list[int]) -> list[int]:
    out, floor = [], 0
    for value in values:
        floor = max(floor, int(value))
        out.append(floor)
    return out


def _fold(word: str) -> str:
    """So khớp chữ của giọng nhận dạng với chữ gốc: bỏ dấu câu, hoa thường, dấu thanh."""
    text = unicodedata.normalize("NFD", word.lower().replace("đ", "d"))
    return "".join(ch for ch in text if ch.isalnum() and not unicodedata.combining(ch))


def refine_with_asr(words: list[str], sentences: list[Sentence], spans: list[tuple[int, int]],
                    asr_words: list[tuple[str, int, int]], slack_ms: int = 120) -> list[int]:
    """Tinh chỉnh mốc từng chữ bằng kết quả nhận dạng (chữ, bắt đầu ms, kết thúc ms) của CHÍNH audio đã ghép.

    Làm theo từng câu: câu đã biết cửa sổ thời gian chính xác nên chỉ so khớp các chữ nhận dạng rơi
    vào cửa sổ đó; chữ nào không khớp được thì nội suy giữa hai chữ đã khớp lân cận. Không bao giờ
    đưa mốc ra ngoài cửa sổ của câu.
    """
    starts = estimate_starts(words, sentences, spans)
    for sentence, (begin, end) in zip(sentences, spans):
        chunk = words[sentence.w0:sentence.w1]
        heard = [(w, s, e) for w, s, e in asr_words if begin - slack_ms <= (s + e) / 2 <= end + slack_ms]
        if not chunk or not heard:
            continue
        keys_a = [_fold(w) for w in chunk]
        keys_b = [_fold(w) for w, _, _ in heard]
        anchors: dict[int, int] = {}
        matcher = difflib.SequenceMatcher(None, keys_a, keys_b, autojunk=False)
        for block in matcher.get_matching_blocks():
            for step in range(block.size):
                if keys_a[block.a + step]:
                    anchors[block.a + step] = min(max(heard[block.b + step][1], begin), end)
        if not anchors:
            continue
        ordered = sorted(anchors.items())
        offsets = [0] * len(chunk)
        known = {0: begin, **dict(ordered)}
        marks = sorted(known.items()) + [(len(chunk), end)]
        for (i0, t0), (i1, t1) in zip(marks, marks[1:]):
            span = max(1, i1 - i0)
            for i in range(i0, i1):
                offsets[i] = t0 + round((t1 - t0) * (i - i0) / span)
        for i, value in enumerate(monotonic(offsets)):
            starts[sentence.w0 + i] = value
    return monotonic(starts)


def build_manifest(words: list[str], starts: list[int], duration_ms: int, audio_name: str, voice: str,
                   aligned: str) -> dict:
    if len(starts) != len(words):
        raise ValueError("số mốc thời gian phải bằng số chữ")
    return {"v": MANIFEST_VERSION, "hash": text_hash(words), "n": len(words), "ms": int(duration_ms),
            "audio": audio_name, "voice": voice, "align": aligned, "t": monotonic(starts)}


def audio_name(chapter_index: int, words: list[str], extension: str = "m4a") -> str:
    return f"{int(chapter_index)}-{text_hash(words)[:8]}.{extension}"
