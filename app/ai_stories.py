"""Stories written by the NIE writing engine, loaded into the library from its `nie-web-export/1` file.

NIE runs on the owner's PC and never talks to this site by itself. The owner exports a story there
(`GET /api/v1/writing/projects/{id}/export?format=json`) and loads the file here, either through
`POST /api/admin/ai-stories/import` or `python -m scripts.import_ai_story export.json`.

What this module guarantees:

* A story is one `novels` row with `source_name = "nie"` and `source_url = "nie://<external_id>"`, so loading
  the same story again updates it instead of duplicating it. The crawler and the translator skip it.
* A chapter NIE marks `needs_review` (written with findings nobody accepted) is not published, and a
  chapter that was already published is left as it is. The count comes back as `held`.
* Chapters go in as finished Vietnamese text. Nothing here calls DeepSeek or any other service.
"""
import hashlib
import re

from sqlalchemy import func, select

from app import links
from app.auth import utcnow
from app.models import Chapter, Novel

FORMAT = "nie-web-export/1"
SOURCE = "nie"
MAX_CHAPTERS = 300
MAX_CHAPTER_CHARS = 100_000
EXTERNAL_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
# NIE genre key -> the site's genre slug (app/catalog.py). Anything else is filed under "khac".
GENRES = {"tien_hiep": "vo-hiep", "huyen_huyen": "huyen-huyen", "do_thi_he_thong": "do-thi",
          "tong_tai_ngon_tinh": "do-thi", "trong_sinh": "do-thi"}


def source_url(external_id: str) -> str:
    return f"nie://{external_id}"


def is_ai_story(novel) -> bool:
    return (novel.source_name or "") == SOURCE


def _text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _chapter(raw) -> dict:
    """One chapter from the export, or ValueError saying what is wrong with it."""
    if not isinstance(raw, dict):
        raise ValueError("Chương phải là một đối tượng.")
    number = raw.get("number")
    if type(number) is not int or not 1 <= number <= 100_000:
        raise ValueError("Số chương không hợp lệ.")
    content = raw.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Chương trống.")
    if len(content) > MAX_CHAPTER_CHARS:
        raise ValueError("Chương dài quá giới hạn.")
    return {"number": number, "title": _text(raw.get("title"), 255) or f"Chương {number}",
            "content": content.strip(), "held": raw.get("needs_review") is not False}


def parse(data) -> dict:
    """Check the envelope; raise ValueError for a file that is not a NIE export. Bad chapters are reported, not fatal."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"Tệp phải có format {FORMAT}.")
    if data.get("ai_generated") is not True:
        raise ValueError("Tệp xuất không ghi là truyện do AI viết.")
    novel = data.get("novel")
    chapters = data.get("chapters")
    if not isinstance(novel, dict) or not isinstance(chapters, list):
        raise ValueError("Thiếu phần novel hoặc chapters.")
    if len(chapters) > MAX_CHAPTERS:
        raise ValueError(f"Mỗi lần nạp tối đa {MAX_CHAPTERS} chương.")
    external_id = novel.get("external_id")
    if not isinstance(external_id, str) or not EXTERNAL_ID.match(external_id):
        raise ValueError("Mã truyện (external_id) không hợp lệ.")
    title = _text(novel.get("title"), 255)
    if not title:
        raise ValueError("Truyện chưa có tên.")
    parsed, invalid, seen = [], [], set()
    for index, raw in enumerate(chapters):
        try:
            chapter = _chapter(raw)
            if chapter["number"] in seen:
                raise ValueError("Trùng số chương.")
        except ValueError as error:
            invalid.append({"index": index, "error": str(error)})
            continue
        seen.add(chapter["number"])
        parsed.append(chapter)
    return {"external_id": external_id, "title": title, "author": _text(novel.get("author"), 255),
            "description": _text(novel.get("description"), 5000), "genre": novel.get("genre"),
            "declared": novel.get("chapter_count") if type(novel.get("chapter_count")) is int else 0,
            "chapters": parsed, "invalid": invalid}


async def import_story(db, data) -> dict:
    """Create or update the story and publish its reviewed chapters. The caller does not need to commit."""
    story = parse(data)
    url = source_url(story["external_id"])
    novel = await db.scalar(select(Novel).where(Novel.source_url == url))
    created = novel is None
    slug = GENRES.get(story["genre"], "khac")
    if created:
        novel = Novel(title=story["title"], title_vi=story["title"], source_url=url, source_name=SOURCE,
                      rights_status="original", visibility="public", source_status="ongoing")
        db.add(novel)
    novel.title = novel.title_vi = story["title"]
    novel.author = story["author"] or None
    novel.description = novel.description_vi = story["description"] or None
    novel.category = slug
    await db.flush()

    existing = {c.chapter_index: c for c in
                (await db.execute(select(Chapter).where(Chapter.novel_id == novel.id))).scalars()}
    result = {"created": created, "novel_id": novel.id, "added": 0, "updated": 0, "unchanged": 0,
              "held": 0, "invalid": story["invalid"]}
    now = utcnow()
    for chapter in story["chapters"]:
        if chapter["held"]:
            result["held"] += 1
            continue
        digest = hashlib.sha256(chapter["content"].encode()).hexdigest()
        row = existing.get(chapter["number"])
        if row is None:
            db.add(Chapter(novel_id=novel.id, chapter_index=chapter["number"], chapter_title_raw=chapter["title"],
                           chapter_title_vi=chapter["title"], url=f"{url}/{chapter['number']}",
                           content_vi=chapter["content"], raw_hash=digest, status="completed", kind="story",
                           translated_at=now))
            result["added"] += 1
        elif row.raw_hash == digest and row.chapter_title_vi == chapter["title"] and row.status == "completed":
            result["unchanged"] += 1
        else:
            row.chapter_title_raw = row.chapter_title_vi = chapter["title"]
            row.content_vi, row.raw_hash = chapter["content"], digest
            row.status, row.kind, row.translated_at, row.error_msg = "completed", "story", now, None
            result["updated"] += 1
    await db.flush()
    novel.translated_chapters = await db.scalar(
        select(func.count()).select_from(Chapter).where(Chapter.novel_id == novel.id, Chapter.status == "completed",
                                                         Chapter.content_vi.isnot(None)))
    novel.total_chapters = max(novel.translated_chapters, story["declared"])
    await links.touch(db, SOURCE)
    await db.commit()
    return result
