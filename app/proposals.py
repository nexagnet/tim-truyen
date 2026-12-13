"""Novel proposals from the radar, and the catalog export the radar reads back.

Nothing here talks to the network or to DeepSeek. A proposal is only a row waiting
for an admin; importing its catalog and translating it are separate, manual steps.
Every field arrives from an outside tool and is treated as untrusted.
"""
import json
import unicodedata

from sqlalchemy import func, select

from app.auth import utcnow
from app.crawler.security import canonical_url
from app.database import dialect_insert
from app import links
from app.models import Novel, NovelProposal  # noqa: F401  (NovelProposal is re-exported for the admin routes)
from app.urls import novel_path

MAX_ROWS = 100   # the write limit in main.py is 64 KB per request
STATUSES = ("proposed", "approved", "rejected", "imported", "duplicate")


def _text(value, limit: int) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", str(value))
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C").strip()
    return text[:limit] or None


def clean_row(raw: dict) -> dict:
    """One validated proposal, or ValueError. The URL must pass the crawler's allowlist,
    so a proposal can never point the importer at a host the crawler would refuse."""
    if not isinstance(raw, dict):
        raise ValueError("Mỗi đề xuất phải là một object.")
    url = canonical_url(str(raw.get("source_url") or raw.get("url") or ""))
    title_zh = _text(raw.get("title_zh"), 255)
    if not title_zh:
        raise ValueError("Thiếu title_zh.")
    evidence = raw.get("evidence")
    if evidence is not None:
        evidence = json.dumps(evidence, ensure_ascii=False)[:2000]
    return {
        "source_url": url,
        "source_name": _text(raw.get("source_name") or raw.get("site"), 100),
        "title_zh": title_zh,
        "title_vi": _text(raw.get("title_vi"), 255),
        "author": _text(raw.get("author"), 255),
        "blurb": _text(raw.get("blurb"), 2000),
        "evidence": evidence,
    }


async def add_proposals(db, rows) -> dict:
    """Insert new proposals. A URL already in the library, or already proposed, is skipped
    (a rejected proposal stays rejected: the radar cannot keep re-asking)."""
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError(f"Cần danh sách tối đa {MAX_ROWS} đề xuất.")
    result = {"added": 0, "existing": 0, "in_library": 0, "invalid": []}
    seen = set()
    for index, raw in enumerate(rows):
        try:
            row = clean_row(raw)
        except ValueError as error:
            result["invalid"].append({"index": index, "error": str(error)})
            continue
        if row["source_url"] in seen:
            result["existing"] += 1
            continue
        seen.add(row["source_url"])
        if await db.scalar(select(Novel.id).where(Novel.source_url == row["source_url"])):
            result["in_library"] += 1
            continue
        inserted = await db.execute(
            dialect_insert(NovelProposal).values(**row)
            .on_conflict_do_nothing(index_elements=["source_url"]).returning(NovelProposal.id))
        if inserted.first() is None:
            result["existing"] += 1
        else:
            result["added"] += 1
    await links.touch(db, "radar")
    await db.commit()
    return result


async def set_status(db, proposal_id: int, status: str, note: str | None = None) -> NovelProposal:
    proposal = await db.get(NovelProposal, proposal_id)
    if proposal is None:
        raise LookupError("Không tìm thấy đề xuất.")
    proposal.status = status
    proposal.reviewed_at = utcnow()
    if note is not None:
        proposal.note = _text(note, 255)
    await db.commit()
    return proposal


async def list_proposals(db, status: str | None = None, limit: int = 200) -> list[NovelProposal]:
    query = select(NovelProposal).order_by(NovelProposal.id.desc()).limit(max(1, min(limit, 500)))
    if status:
        query = query.where(NovelProposal.status == status)
    return list((await db.execute(query)).scalars())


async def proposal_counts(db) -> dict:
    rows = (await db.execute(select(NovelProposal.status, func.count()).group_by(NovelProposal.status))).all()
    return {status: count for status, count in rows}


def proposal_dict(p: NovelProposal) -> dict:
    return {
        "id": p.id, "source_url": p.source_url, "source_name": p.source_name, "title_zh": p.title_zh,
        "title_vi": p.title_vi, "author": p.author, "blurb": p.blurb, "status": p.status,
        "novel_id": p.novel_id, "note": p.note, "evidence": json.loads(p.evidence) if p.evidence else None,
    }


def catalog_row(novel: Novel, site_url: str = "") -> dict:
    """One line of the catalog the radar matches against, and the proof of a translation it links to."""
    path = novel_path(novel)
    return {
        "novel_id": novel.id,
        "title_zh": novel.title,
        "title_vi": novel.title_vi if novel.title_vi and novel.title_vi != novel.title else "",
        "author": novel.author or "",
        "blurb": (novel.description or "")[:1000],
        "site": novel.source_name or "",
        "url": novel.source_url,
        "total_chapters": novel.total_chapters or 0,
        "translated_chapters": novel.translated_chapters or 0,
        "web_path": path,
        "web_url": f"{site_url.rstrip('/')}{path}" if site_url else "",
    }
