"""Read-only data checks for an admin to review. Nothing here changes a row."""
from collections import defaultdict

from sqlalchemy import select

from app.crawler.identity import normalize_author
from app.models import Novel


async def shared_author_report(db, minimum: int = 2) -> list[dict]:
    """Authors credited on several differently-named novels.

    A real author often has several books, so this only lists candidates: a wrong
    author (one name copied onto unrelated books) shows up as a large group.
    """
    rows = (await db.execute(select(Novel.id, Novel.title, Novel.title_vi, Novel.author, Novel.source_url)
                             .where(Novel.author.isnot(None)))).all()
    groups = defaultdict(list)
    for row in rows:
        key = normalize_author(row.author or "")
        if key:
            groups[key].append(row)
    report = []
    for key, novels in groups.items():
        titles = {novel.title for novel in novels}
        if len(titles) >= minimum:
            report.append({"author": novels[0].author, "works": len(titles),
                           "novels": [{"id": n.id, "title": n.title, "title_vi": n.title_vi, "source_url": n.source_url}
                                      for n in sorted(novels, key=lambda n: n.id)]})
    return sorted(report, key=lambda item: (-item["works"], item["author"]))


async def clean_chapter_text(db, apply: bool = False, batch: int = 200) -> dict:
    """Remove share/ad lines and a repeated leading title from stored chapters.

    Dry run by default: nothing is written unless apply=True. Only chapters whose text would change are touched,
    and raw_hash follows the cleaned raw text so the next crawl does not flag the chapter as "source changed".
    """
    import hashlib

    from sqlalchemy import update

    from app.chapter_text import strip_ad_lines, strip_leading_title
    from app.models import Chapter

    report = {"scanned": 0, "raw_changed": 0, "vi_changed": 0, "novels": {}}
    last_id = 0
    while True:
        rows = (await db.execute(select(Chapter.id, Chapter.novel_id, Chapter.content_raw, Chapter.content_vi,
                                        Chapter.chapter_title_vi).where(Chapter.id > last_id)
                                 .order_by(Chapter.id).limit(batch))).all()
        if not rows:
            break
        last_id = rows[-1].id
        for row in rows:
            report["scanned"] += 1
            values = {}
            if row.content_raw:
                cleaned = strip_ad_lines(row.content_raw)
                if cleaned and cleaned != row.content_raw.strip():
                    values.update(content_raw=cleaned, raw_hash=hashlib.sha256(cleaned.encode("utf-8")).hexdigest())
                    report["raw_changed"] += 1
            if row.content_vi:
                cleaned = strip_leading_title(strip_ad_lines(row.content_vi), row.chapter_title_vi or "")
                if cleaned and cleaned != row.content_vi:
                    values["content_vi"] = cleaned
                    report["vi_changed"] += 1
            if values:
                report["novels"][row.novel_id] = report["novels"].get(row.novel_id, 0) + 1
                if apply:
                    await db.execute(update(Chapter).where(Chapter.id == row.id).values(**values))
        if apply:
            await db.commit()
    return report
