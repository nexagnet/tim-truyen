"""Logic behind chapter listening: sentences, per-word timings, the follow-the-word scroll maths.

The JavaScript functions run under node and are compared with the Python that produced the audio, because
the page pairs "word k" with "timing k" and both sides must split text identically.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import audio_tools as tools

NODE = shutil.which("node")
TTS_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "tts.js"
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

SAMPLE = "\n\n".join([
    "“Ngươi là ai?” Hắn hỏi. Ta không đáp... Gió thổi qua núi, mây trôi ngang trời, kiếm khí tung hoành "
    "khắp bốn phương tám hướng, không ai dám tiến lên một bước nào cả dù chỉ là nửa bước chân, "
    "bởi vì ai cũng biết người kia mạnh đến mức nào và nguy hiểm ra sao khi nổi giận lên thì trời long đất lở.",
    "Ừ. Được. Vậy thì đi thôi!",
    "Giá 3.5 đồng, tức 12,5 phần trăm; thế mà vẫn mua. Hết.",
    "Một câu không có dấu chấm ở cuối",
])


def run_node(script: str, payload=None):
    code = f"const t = require({json.dumps(str(TTS_JS))}); const input = JSON.parse(require('fs').readFileSync(0,'utf8'));\n{script}"
    result = subprocess.run([NODE, "-e", code], input=json.dumps(payload), capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


# ---- Python: words, sentences, timings -------------------------------------------------------

def test_words_follow_the_page_and_the_hash_is_stable():
    words, owner = tools.words_of(tools.paragraphs_of("  Xin chào  bạn ơi  \n\n\n Đoạn hai. \n"))
    assert words == ["Xin", "chào", "bạn", "ơi", "Đoạn", "hai."] and owner == [0, 0, 0, 0, 1, 1]
    assert tools.text_hash(words) == tools.text_hash(list(words)) and len(tools.text_hash(words)) == 16
    assert tools.text_hash(words) != tools.text_hash(words[:-1])


def test_whitespace_is_the_same_set_javascript_calls_whitespace():
    # \x85 and \x1c are whitespace to Python's str.split() but not to JavaScript's \s; ﻿ the other way round.
    assert tools.split_words("a\x85b c﻿d　e") == ["a\x85b", "c", "d", "e"]


def test_sentences_cover_every_word_once_and_respect_paragraphs():
    words, owner = tools.words_of(tools.paragraphs_of(SAMPLE))
    sentences = tools.split_sentences(words, owner)
    assert sentences[0].w0 == 0 and sentences[-1].w1 == len(words)
    for before, after in zip(sentences, sentences[1:]):
        assert before.w1 == after.w0
    for sentence in sentences:
        assert len({owner[k] for k in range(sentence.w0, sentence.w1)}) == 1       # không câu nào vắt qua hai đoạn
        assert len(sentence.text) <= tools.MAX_SENTENCE_CHARS * 1.5
    assert sentences[-1].paragraph_end and sentences[-1].text.endswith("cuối")
    assert any(s.text.startswith("Ừ. Được.") for s in sentences)                    # câu quá ngắn gộp vào nhau
    long_one = [s for s in sentences if owner[s.w0] == 0 and s.w0 >= 5]
    assert len(long_one) >= 2                                                       # câu dài cắt ở dấu phẩy


def test_decimal_numbers_do_not_end_a_sentence():
    words, owner = tools.words_of(["Giá 3.5 đồng, tức 12,5 phần trăm; thế mà vẫn mua."])
    assert len(tools.split_sentences(words, owner)) == 1


def test_sentence_times_and_word_estimates_are_exact_per_sentence():
    words, owner = tools.words_of(tools.paragraphs_of(SAMPLE))
    sentences = tools.split_sentences(words, owner)
    durations = [400 + 60 * (s.w1 - s.w0) for s in sentences]
    spans, silences = tools.build_sentence_times(durations, sentences)
    for (begin, end), duration in zip(spans, durations):
        assert end - begin == duration
    for (_, end), (begin, _) in zip(spans, spans[1:]):
        assert begin - end in (tools.SENTENCE_PAUSE_MS, tools.PARAGRAPH_PAUSE_MS)
    starts = tools.estimate_starts(words, sentences, spans)
    assert starts == sorted(starts) and len(starts) == len(words)
    for sentence, (begin, end) in zip(sentences, spans):
        assert starts[sentence.w0] == begin                                          # câu bắt đầu đúng mốc đã đo
        assert all(begin <= starts[k] < end for k in range(sentence.w0, sentence.w1))


def test_asr_refines_words_and_never_leaves_the_sentence():
    words, owner = tools.words_of(["Ta đi tìm kiếm thanh đao của hắn, rồi lại về."])
    sentences = tools.split_sentences(words, owner)
    spans = [(1000, 5000)]
    estimate = tools.estimate_starts(words, sentences, spans)
    heard = [("ta", 1000, 1200), ("đi", 1300, 1500), ("tìm", 1600, 1900), ("kiếm", 2400, 2900),   # "kiếm" nói chậm
             ("thanh", 3000, 3300), ("đao", 3400, 3700), ("của", 3800, 3900), ("hắn", 4000, 4300),
             ("rồi", 4500, 4600), ("lại", 4700, 4800), ("về", 4900, 5000),
             ("xa", 9000, 9500)]                                                              # ngoài câu: bị bỏ qua
    refined = tools.refine_with_asr(words, sentences, spans, heard)
    assert refined[3] == 2400 and refined[4] == 3000 and refined[0] == 1000
    assert refined != estimate and refined == sorted(refined)
    assert all(1000 <= value <= 5000 for value in refined)
    # nhận dạng sai/thiếu thì giữ ước lượng, không đưa mốc lạ vào
    assert tools.refine_with_asr(words, sentences, spans, [("lalala", 1500, 1600)]) == estimate
    assert tools.refine_with_asr(words, sentences, spans, []) == estimate


def test_manifest_needs_one_timing_per_word():
    words = ["a", "b", "c"]
    manifest = tools.build_manifest(words, [0, 500, 400], 1200, "1-deadbeef.m4a", "v", "estimate")
    assert manifest["t"] == [0, 500, 500] and manifest["n"] == 3 and manifest["hash"] == tools.text_hash(words)
    with pytest.raises(ValueError):
        tools.build_manifest(words, [0, 1], 1000, "x", "v", "estimate")


# ---- JavaScript: same answers as Python, and the scroll maths -------------------------------------

@needs_node
def test_javascript_splits_sentences_exactly_like_python():
    words, owner = tools.words_of(tools.paragraphs_of(SAMPLE))
    expected = [[s.w0, s.w1] for s in tools.split_sentences(words, owner)]
    got = run_node("console.log(JSON.stringify(t.splitSentences(input.words, input.owner).map(s => [s.w0, s.w1])))",
                   {"words": words, "owner": owner})
    assert got == expected


@needs_node
def test_javascript_finds_the_word_for_a_time_and_the_sentence_for_a_word():
    result = run_node("""
      const starts = [0, 300, 650, 650, 1200, 2000];
      const sentences = [{w0:0,w1:2},{w0:2,w1:4},{w0:4,w1:6}];
      console.log(JSON.stringify({
        at: [-5, 0, 299, 300, 649, 650, 1199, 1200, 1999, 2000, 99999].map(ms => t.wordIndexAtTime(starts, ms)),
        sentence: [0,1,2,3,4,5].map(k => t.sentenceOfWord(sentences, k)),
        empty: t.wordIndexAtTime([], 5),
      }));""", None)
    assert result["at"] == [0, 0, 0, 1, 1, 3, 3, 4, 4, 5, 5]      # hai chữ cùng mốc: lấy chữ sau
    assert result["sentence"] == [0, 0, 1, 1, 2, 2] and result["empty"] == -1


@needs_node
def test_scroll_target_keeps_the_word_at_the_anchor_and_stays_inside_the_page():
    result = run_node("""
      const base = { viewH: 800, topInset: 56, bottomInset: 160, maxScroll: 5000 };
      const out = {
        mid: t.scrollTarget({ ...base, scrollY: 1000, centerY: 600 }),          // chữ ở thấp: cuộn xuống
        already: t.scrollTarget({ ...base, scrollY: 1000, centerY: 56 + (800 - 56 - 160) * t.ANCHOR }),
        top: t.scrollTarget({ ...base, scrollY: 100, centerY: 20 }),            // không cuộn âm
        end: t.scrollTarget({ ...base, scrollY: 4900, centerY: 700 }),          // không cuộn quá cuối trang
        tiny: t.scrollTarget({ viewH: 200, topInset: 90, bottomInset: 90, maxScroll: 900, scrollY: 300, centerY: 150 }),
        visible: [t.isVisible(300, { ...base }), t.isVisible(20, base), t.isVisible(700, base)],
      };
      console.log(JSON.stringify(out));""", None)
    anchor = 56 + (800 - 56 - 160) * 0.4
    assert result["mid"] == pytest.approx(1000 + 600 - anchor)
    assert result["already"] == pytest.approx(1000)
    assert result["top"] == 0 and result["end"] == 5000
    assert 0 <= result["tiny"] <= 900
    assert result["visible"] == [True, False, False]


@needs_node
def test_follow_step_glides_without_overshoot_and_does_not_depend_on_frame_rate():
    result = run_node("""
      const run = (dt, ms) => { let y = 0; const trail = []; for (let t0 = 0; t0 < ms; t0 += dt) { y = t.followStep(y, 100, dt, 800); trail.push(y); } return trail; };
      const a = run(16, 400), b = run(33, 400);
      console.log(JSON.stringify({
        monotonic: a.every((v, i) => i === 0 || v >= a[i-1]), over: Math.max(...a), first: a[0],
        a: a[a.length - 1], b: b[b.length - 1],
        jump: t.followStep(0, 9000, 16, 800), done: t.followStep(99.8, 100, 16, 800), zero: t.followStep(0, 100, 0, 800),
      }));""", None)
    assert result["monotonic"] and result["over"] <= 100                         # trượt một chiều, không vượt quá đích
    assert result["first"] < 20                                                  # bước đầu nhỏ: không giật
    assert abs(result["a"] - result["b"]) < 6                                    # 60 hay 30 khung/giây đều tới nơi như nhau
    assert result["jump"] == 9000 and result["done"] == 100 and result["zero"] == 0


@needs_node
def test_manifest_check_rejects_anything_that_could_misalign_the_words():
    good = {"v": 1, "n": 3, "t": [0, 100, 250], "ms": 400, "audio": "7-0123abcd.m4a", "hash": "x" * 16}
    result = run_node("""
      const good = input;
      const bad = (patch) => t.checkManifest({ ...good, ...patch }, 3) === null;
      console.log(JSON.stringify({
        ok: t.checkManifest(good, 3) !== null, wrongCount: t.checkManifest(good, 4) === null,
        version: bad({ v: 2 }), short: bad({ t: [0, 100] }), backwards: bad({ t: [0, 200, 100] }),
        notNumber: bad({ t: [0, '5', 9] }), nan: bad({ t: [0, null, 9] }), noDuration: bad({ ms: 0 }),
        traversal: bad({ audio: '../../etc/passwd' }), scheme: bad({ audio: 'https://evil.example/a.m4a' }),
        extension: bad({ audio: '7-0123abcd.exe' }), nothing: t.checkManifest(null, 3) === null,
      }));""", good)
    assert all(result.values()), result


@needs_node
def test_voice_ranking_prefers_natural_voices():
    result = run_node("""
      const names = [{ name: 'Microsoft An Online (Natural) - Vietnamese', localService: false }, { name: 'Google tiếng Việt', localService: false },
                     { name: 'Linh', localService: true }];
      console.log(JSON.stringify(names.map(t.rankVoice)));""", None)
    assert result[0] > result[1] > result[2]
