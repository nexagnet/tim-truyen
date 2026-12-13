"""Remove source-site advertising and page furniture from scraped chapter text.

Scraped chapters carry lines the source (or the site it copied from) injects:
"remember our new domain", 塔读小说 slogans deliberately salted with junk
characters, "click next page" prompts, HTML entity debris and the link text of
the next chapter. Translating them wastes tokens and puts ads in front of
readers, so every raw chapter passes through :func:`clean_content` before it is
stored, and ``scripts/clean_raw_content.py`` applies the same function to rows
stored before this existed.

The patterns live in ``ad_patterns.toml`` so new ones can be added without
touching code. Matching is per line and conservative: story sentences that
merely contain 继续阅读 or 下一页 are kept.
"""
from __future__ import annotations

import html
import re
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

PATTERNS_FILE = Path(__file__).with_name("ad_patterns.toml")

# Titles that read as a numbered chapter (第12章, 12、, 十三章, mission2－5, 楔子...).
_NUMBERED_TITLE = re.compile(
    r"^\s*(第\s*[0-9０-９一二三四五六七八九十百千万零〇两]+\s*[章节回卷集部篇幕]"
    r"|[0-9０-９]+\s*[、.．,，:：\s]"
    r"|[一二三四五六七八九十百千零〇两]+\s*[章节回、.．]"
    r"|序章|序言|序幕|楔子|引子|尾声|终章|后记|番外|外传|卷[0-9一二三四五六七八九十]"
    r"|mission|chapter|ch\.?\s*\d|prologue|epilogue)",
    re.IGNORECASE)
_NOTICE_WORDS = re.compile(
    r"(请假|假条|感言|公告|通知|说明|致歉|抱歉|道歉|断更|停更|更新时间|抽奖|征集|求.{0,4}票|欢迎收藏|打赏|新书|完本感言|上架)")
_NOTICE_BODY_WORDS = re.compile(
    r"(码字|更新|请假|断更|停更|抱歉|书友|读者|月票|推荐票|收藏|上架|存稿|订阅|打赏|感谢|作者)")
NOTICE_MAX_LEN = 400
NOTICE_KEYWORD_MAX_LEN = 3000
IMAGE_MAX_TEXT = 150
_IMAGE_MARKER = re.compile(r"\[\[\[cp\|[^\]\n]{0,300}\]\]\]")
# Lines made only of these are part of the story (silence, dash, scene break), not debris.
STORY_PUNCTUATION = frozenset(".。…·‥—–―─-*＊=＝#＃")
# A character shouting or asking with no words ("！", "？？？", "“？！”") is story too.
_REACTION = re.compile(r'[“"「『]?[？?！!]{1,6}[”"」』]?')
_TAG = re.compile(r"</?[a-zA-Z][^<>\n]{0,60}>")


@dataclass
class CleanResult:
    text: str
    removed: list[str] = field(default_factory=list)
    truncated: bool = False
    images: int = 0
    edited: list[tuple[str, str]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.removed or self.edited or self.images)


@dataclass(frozen=True)
class _Rules:
    contains: tuple[str, ...]
    exact: frozenset[str]
    regex: tuple[re.Pattern, ...]
    junk: frozenset[str]
    fuzzy: tuple[tuple[tuple[str, ...], int], ...]
    appeals_enabled: bool
    appeals_max_len: int
    appeals: tuple[re.Pattern, ...]
    dialogue_marks: frozenset[str]
    page_markers: tuple[re.Pattern, ...]
    continue_hints: tuple[str, ...]
    inline: tuple[re.Pattern, ...]


@lru_cache(maxsize=4)
def load_rules(path: str | None = None) -> _Rules:
    data = tomllib.loads(Path(path or PATTERNS_FILE).read_text(encoding="utf-8"))
    appeals = data.get("author_appeals", {})
    markers = data.get("page_markers", {})
    return _Rules(
        contains=tuple(data.get("contains", ())),
        exact=frozenset(data.get("exact", ())),
        regex=tuple(re.compile(p, re.IGNORECASE) for p in data.get("regex", ())),
        junk=frozenset(data.get("junk_chars", "")),
        fuzzy=tuple((tuple(_fold(word, frozenset()) for word in rule["all_of"]), int(rule.get("max_len", 80)))
                    for rule in data.get("fuzzy", ())),
        appeals_enabled=bool(appeals.get("enabled", True)),
        appeals_max_len=int(appeals.get("max_len", 70)),
        appeals=tuple(re.compile(p) for p in appeals.get("regex", ())),
        dialogue_marks=frozenset(appeals.get("dialogue_marks", "")),
        page_markers=tuple(re.compile(p) for p in markers.get("regex", ())),
        continue_hints=tuple(markers.get("continue_hints", ())),
        inline=tuple(re.compile(p, re.IGNORECASE) for p in (
            *data.get("inline", {}).get("remove", ()), *data.get("inline", {}).get("inline_appeals", ()))),
    )


def _fold(text: str, junk: frozenset[str]) -> str:
    return "".join(ch for ch in text if ch not in junk and not ch.isspace()).lower()


def _unescape(line: str) -> str:
    # Sources double-escape ("&amp;lt;/a&amp;gt;"); unescape until stable.
    for _ in range(3):
        decoded = html.unescape(line)
        if decoded == line:
            break
        line = decoded
    return line.replace("\xa0", " ").replace("　", " ")


def is_page_marker(line: str, rules: _Rules | None = None) -> bool:
    rules = rules or load_rules()
    stripped = line.strip()
    return any(pattern.search(stripped) for pattern in rules.page_markers)


def _strip_trailing_marker(line: str, rules: _Rules) -> str | None:
    """The line without a page prompt glued to its end, or None when it has none."""
    for pattern in rules.page_markers:
        tail = _tail_pattern(pattern.pattern)
        found = tail.search(line)
        if found and found.start() > 0 and line[:found.start()].strip():
            return line[:found.start()].strip()
    return None


@lru_cache(maxsize=32)
def _tail_pattern(source: str) -> re.Pattern:
    return re.compile(source[1:] if source.startswith("^") else source)


def has_continue_hint(text: str, rules: _Rules | None = None) -> bool:
    """True when the page says it continues on another page."""
    rules = rules or load_rules()
    return any(is_page_marker(line, rules) or _strip_trailing_marker(line.strip(), rules) is not None
               for line in text.splitlines())


def is_ad_line(line: str, rules: _Rules | None = None) -> bool:
    rules = rules or load_rules()
    stripped = line.strip()
    if not stripped:
        return False
    if stripped in rules.exact or any(token in stripped for token in rules.contains):
        return True
    if any(pattern.search(stripped) for pattern in rules.regex):
        return True
    folded = _fold(stripped, rules.junk)
    if not folded:
        # Nothing but junk characters left: "&lt;/a&gt;" debris, "~~~". But "......", "——" and "*****" are
        # story: a character's silence, a dash, a scene break. Keep those.
        if _REACTION.fullmatch(stripped):
            return False
        return not all(ch in STORY_PUNCTUATION or ch.isspace() for ch in stripped)
    for words, max_len in rules.fuzzy:
        if len(folded) <= max_len and all(word in folded for word in words):
            return True
    if (rules.appeals_enabled and len(stripped) <= rules.appeals_max_len
            and not any(mark in stripped for mark in rules.dialogue_marks)
            and any(pattern.search(stripped) for pattern in rules.appeals)):
        return True
    return False


def clean_content(text: str | None, rules: _Rules | None = None) -> CleanResult:
    """Strip ads and page furniture; report whether the chapter is cut short.

    ``truncated`` is True when a "continue on the next page" prompt is followed
    by nothing but ads: the stored text is page one of several, and saving it
    as the chapter would publish half a chapter.
    """
    rules = rules or load_rules()
    if not text:
        return CleanResult(text or "")
    kept: list[str] = []
    removed: list[str] = []
    edited: list[tuple[str, str]] = []
    images = 0
    last_marker_at: int | None = None
    for raw_line in text.splitlines():
        line = _unescape(raw_line)
        images += len(_IMAGE_MARKER.findall(line))
        for pattern in rules.inline:
            line = pattern.sub("", line)
        line = _TAG.sub("", line).strip()
        original = raw_line.strip()
        if not line:
            if original:
                removed.append(original)
            continue
        if is_page_marker(line, rules):
            removed.append(original)
            last_marker_at = len(kept)
            continue
        head = _strip_trailing_marker(line, rules)
        if head is not None:
            # "…câu truyện。本章未完，请点击下一页继续": the prompt is glued to the last sentence.
            edited.append((original, head))
            kept.append(head)
            last_marker_at = len(kept)
            continue
        if is_ad_line(line, rules):
            removed.append(original)
            continue
        if line != original:
            edited.append((original, line))
        kept.append(line)
    truncated = last_marker_at is not None and last_marker_at == len(kept)
    return CleanResult("\n\n".join(kept), removed, truncated, images, edited)


def _numbered(title: str) -> bool:
    # Any digit counts: "章1", "mission2－5". A note dated "请假条 12.7" still
    # needs its keyword plus a short body to be a notice.
    return bool(_NUMBERED_TITLE.match(title or "") or re.search(r"[0-9０-９]", title or ""))


def classify_chapter(title: str | None, text: str | None, rules: _Rules | None = None) -> str:
    """'story', 'notice' (author's note: leave, thanks, vote begging) or 'image'.

    Decided on the cleaned text. Rules, from the stored library:
      - image: source illustrations ([[[cp|...]]]) with almost no text left;
      - notice: an unnumbered title (no chapter number, no digit) over a short
        body that talks to readers (请假, 更新, 月票, 书友...), or a notice
        keyword in the title (请假, 感言, 公告, 抽奖...) on a short or
        unnumbered chapter of under 3000 characters.
    Long numbered chapters stay 'story' even with 求月票 in the title: authors
    tag ordinary chapters that way. Admins can override any decision.
    """
    title = (title or "").strip()
    original = text or ""
    cleaned = clean_content(original, rules)
    length = len(re.sub(r"\s", "", cleaned.text))
    if cleaned.images and length < IMAGE_MAX_TEXT:
        return "image"
    numbered = _numbered(title)
    keyword = bool(_NOTICE_WORDS.search(title))
    if not numbered and length < NOTICE_MAX_LEN and (keyword or _NOTICE_BODY_WORDS.search(cleaned.text)):
        return "notice"
    if keyword and length < NOTICE_KEYWORD_MAX_LEN and (not numbered or length < NOTICE_MAX_LEN):
        return "notice"
    return "story"


KIND_LABELS = {"story": "Truyện", "notice": "Lời tác giả", "image": "Ảnh minh hoạ"}
CHAPTER_KINDS = tuple(KIND_LABELS)
