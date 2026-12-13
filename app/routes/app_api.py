"""Read-only JSON API for the Android app (android/ in this repository).

Public by design, like the pages it mirrors: nothing here changes data except the usual
once-a-day view count, and nothing here is an admin action (those live in routes/admin.py).
The same copyright rules as the website apply: hidden works are absent from every list and
answer 410, "info only" works have no chapter text (rights.listed / rights.readable).

Everything the app shows comes from here; the text is data from a scraped site, so the
app renders it as plain text and never as markup.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, load_only

from app import catalog, config, rights
from app.chapter_text import chapter_body
from app.database import get_db
from app.models import Chapter, Novel
from app.routes.public import CHAPTERS_PER_PAGE, PAGE_SIZE, featured_novels, readable_chapter, record_view
from app.urls import novel_path

router = APIRouter(prefix="/api/app/v1")

# Ask the CDN and the app to reuse a list for a minute: the app is opened far more than the library changes.
LIST_CACHE = "public, max-age=60"
CHAPTER_CACHE = "public, max-age=300"
HOME_LIMIT = 12


def novel_card(novel: Novel) -> dict:
    return {
        "id": novel.id, "title": novel.title_vi or novel.title, "title_raw": novel.title, "author": novel.author,
        "cover": novel.cover_url, "genre": catalog.genre_name(novel.category), "genre_slug": novel.category,
        "status": novel.source_status, "total_chapters": novel.total_chapters or 0,
        "translated_chapters": novel.translated_chapters or 0, "views": novel.view_count or 0,
        "rating": round(novel.rating_sum / novel.rating_count, 1) if novel.rating_count else None,
        "readable": rights.is_readable(novel), "path": novel_path(novel),
    }


def with_cache(payload, seconds_header: str = LIST_CACHE) -> JSONResponse:
    return JSONResponse(payload, headers={"Cache-Control": seconds_header})


def gone(novel: Novel, *, need_text: bool):
    """The 410 an app request for a removed work gets; None when it may be served."""
    if not rights.is_listed(novel):
        return JSONResponse({"detail": "Tác phẩm này đã được gỡ khỏi trang theo yêu cầu bản quyền.", "removed": True},
                            status_code=410, headers={"Cache-Control": "public, max-age=0, s-maxage=300"})
    if need_text and not rights.is_readable(novel):
        return JSONResponse({"detail": "Nội dung chương của truyện này không hiển thị tại đây vì chưa đủ quyền đăng.",
                             "removed": True, "info_only": True}, status_code=410,
                            headers={"Cache-Control": "public, max-age=0, s-maxage=300"})
    return None


async def load_novel(db: AsyncSession, novel_id: int) -> Novel:
    novel = await db.get(Novel, novel_id) if 0 < novel_id < 2**31 else None
    if novel is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    return novel


@router.get("/meta")
async def meta():
    """Genres and orderings, so the app has no copy of them to keep in step."""
    return with_cache({
        "site_name": config.SITE_NAME,
        "genres": [{"slug": slug, "name": name} for slug, _code, _source, name in catalog.GENRES],
        "sorts": [{"key": key, "label": label} for key, (label, _terms) in catalog.GENRE_SORTS.items()],
        "boards": {
            "viet": [{"key": key, "label": label} for key, (label, _col) in catalog.VI_ORDERINGS.items()],
            "trung": [{"key": key, "label": label} for key, (label, _col) in catalog.CN_ORDERINGS.items()],
        },
    }, "public, max-age=3600")


@router.get("/home")
async def home(db: AsyncSession = Depends(get_db)):
    featured = await featured_novels(db)
    popular = (await db.scalars(
        select(Novel).where(rights.listed()).order_by(Novel.request_count.desc(), Novel.updated_at.desc(), Novel.id)
        .limit(HOME_LIMIT))).all()
    updated = (await db.scalars(
        select(Novel).where(rights.readable(), Novel.translated_chapters > 0)
        .order_by(Novel.updated_at.desc(), Novel.id).limit(HOME_LIMIT))).all()
    return with_cache({
        "featured": [{**novel_card(item["novel"]), "read_index": item["read_index"]} for item in featured],
        "popular": [novel_card(novel) for novel in popular],
        "updated": [novel_card(novel) for novel in updated],
    })


@router.get("/novels")
async def novels(q: str = Query("", max_length=100), genre: str = Query("", max_length=40),
                 sort: str = Query("", max_length=20), board: str = Query("", max_length=10),
                 status: str = Query("", max_length=20), translated: int = Query(0, ge=0, le=1),
                 page: int = Query(1, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    """One list endpoint for search, genres and rankings (the three pages of the website)."""
    term = q.strip()
    if term:
        query = select(Novel).where(catalog.search_filter(term), rights.listed()).order_by(
            Novel.view_count.desc(), Novel.updated_at.desc(), Novel.id)
    elif board in ("viet", "trung"):
        _chosen, _label, query = catalog.ranked_query(board, sort)
        query = query.where(rights.listed())
    else:
        query = select(Novel).where(rights.listed())
        sort = sort if sort in catalog.GENRE_SORTS else "doc-nhieu"
        query = query.order_by(*catalog.GENRE_SORTS[sort][1], Novel.id)
    if genre in catalog.BY_SLUG:
        query = query.where(Novel.category == genre)
    if status in catalog.STATUS_LABELS:
        query = query.where(Novel.source_status == status)
    if translated:
        query = query.where(Novel.translated_chapters > 0)
    total = int(await db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0)
    rows = (await db.scalars(query.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))).all()
    return with_cache({"items": [novel_card(row) for row in rows], "total": total, "page": page, "page_size": PAGE_SIZE})


@router.get("/novels/{novel_id}")
async def novel_detail(novel_id: int, db: AsyncSession = Depends(get_db)):
    novel = await load_novel(db, novel_id)
    if refusal := gone(novel, need_text=False):
        return refusal
    first = None
    if rights.is_readable(novel):
        first = await db.scalar(select(func.min(Chapter.chapter_index)).where(Chapter.novel_id == novel_id, *readable_chapter()))
    info_only = not rights.is_readable(novel)
    return with_cache({
        **novel_card(novel),
        "description": novel.description_vi or novel.description or "",
        "first_readable": first,
        "info_only": info_only,
        "official_url": await rights.official_url(db, novel_id) if info_only else None,
    })


@router.get("/novels/{novel_id}/chapters")
async def chapter_list(novel_id: int, page: int = Query(1, ge=1, le=10000), db: AsyncSession = Depends(get_db)):
    """One page of the table of contents, 100 chapters, so a 7,000-chapter novel is not one huge reply."""
    novel = await load_novel(db, novel_id)
    if refusal := gone(novel, need_text=True):
        return refusal
    total = int(await db.scalar(select(func.count(Chapter.id)).where(Chapter.novel_id == novel_id)) or 0)
    rows = (await db.execute(
        select(Chapter.chapter_index, Chapter.chapter_title_vi, Chapter.chapter_title_raw, Chapter.status, Chapter.content_vi.isnot(None))
        .where(Chapter.novel_id == novel_id).order_by(Chapter.chapter_index)
        .limit(CHAPTERS_PER_PAGE).offset((page - 1) * CHAPTERS_PER_PAGE))).all()
    return with_cache({
        "total": total, "page": page, "page_size": CHAPTERS_PER_PAGE,
        "items": [{"index": row[0], "title": row[1] or row[2] or f"Chương {row[0]}",
                   "translated": row[3] == "completed" and bool(row[4])} for row in rows],
    })


@router.get("/novels/{novel_id}/chapters/{chapter_index}")
async def chapter_text(novel_id: int, chapter_index: int, request: Request, db: AsyncSession = Depends(get_db)):
    """A chapter as paragraphs of plain text, plus the neighbours a reader can open next."""
    novel = await load_novel(db, novel_id)
    if refusal := gone(novel, need_text=True):
        return refusal
    chapter = (await db.execute(
        select(Chapter).options(defer(Chapter.content_raw, raiseload=True))
        .where(Chapter.novel_id == novel_id, Chapter.chapter_index == chapter_index))).scalar_one_or_none()
    if chapter is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chương này.")
    translated = chapter.status == "completed" and bool(chapter.content_vi)
    paragraphs = [line.strip() for line in chapter_body(chapter).split("\n") if line.strip()] if translated else []

    neighbour = load_only(Chapter.chapter_index, Chapter.chapter_title_vi, Chapter.chapter_title_raw, raiseload=True)
    previous = (await db.execute(select(Chapter).options(neighbour).where(
        Chapter.novel_id == novel_id, Chapter.chapter_index < chapter_index, *readable_chapter())
        .order_by(Chapter.chapter_index.desc()).limit(1))).scalar_one_or_none()
    following = (await db.execute(select(Chapter).options(neighbour).where(
        Chapter.novel_id == novel_id, Chapter.chapter_index > chapter_index, *readable_chapter())
        .order_by(Chapter.chapter_index).limit(1))).scalar_one_or_none()
    await record_view(db, request, novel_id)

    def link(row):
        return None if row is None else {"index": row.chapter_index, "title": row.chapter_title_vi or row.chapter_title_raw}

    return with_cache({
        "novel_id": novel_id, "novel_title": novel.title_vi or novel.title,
        "index": chapter.chapter_index, "title": chapter.chapter_title_vi or chapter.chapter_title_raw,
        "translated": translated, "paragraphs": paragraphs,
        "previous": link(previous), "next": link(following),
    }, CHAPTER_CACHE)
