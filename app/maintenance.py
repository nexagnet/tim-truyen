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
