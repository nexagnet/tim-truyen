import asyncio
import datetime
import json
import logging
from typing import Optional

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, FileResponse, Response, RedirectResponse
from xml.sax.saxutils import escape as xml_escape
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, func, desc
from sqlalchemy.orm import defer, load_only
from app import config, view_counter
from app.auth import check_origin, require_admin, require_user, keyed_hash, utcnow
from app.database import get_db, AsyncSessionLocal, dialect_insert
from app import comment_guard, legal, turnstile
from app.models import Novel, Chapter, Glossary, SystemSetting, Comment, CommentReport, Interaction, NovelDailyView, NovelRating
from app import catalog, rights
from app.search import semantic
from app.search.jev import JevClient, JevError
from app.schemas import RightsClaimCreate
from app.schemas import (CommentReport as CommentReportRequest, CrawlRequest, TranslateRequest, BatchTranslateRequest, SyncConfigRequest, GlossaryCreate, DiscoverHotRequest, CommentCreate)
from app.crawler import get_crawler
from app.crawler.auto_updater import auto_updater
from app.translator import translation_manager
from app.translator.batch_manager import batch_manager
from app.exporters import export_to_txt, export_to_epub
from app.urls import chapter_path, novel_path, parse_novel_ref
from app.web import templates
from app.seo import book_jsonld, breadcrumb_jsonld, script_safe

logger = logging.getLogger(__name__)

router = APIRouter()

CHAPTERS_PER_PAGE = 100
MAX_SITEMAP_URLS = 50_000  # the protocol's per-file ceiling
SITEMAP_CACHE = "public, max-age=0, s-maxage=3600"


def site_base(request: Request) -> str:
    return config.SITE_URL or str(request.base_url).rstrip("/")


def xml_document(root: str, entries: list[tuple[str, Optional[datetime.datetime]]], child: str) -> Response:
    """One sitemap file. Every value is escaped: titles never appear here, but URLs
    are built from configuration and database ids."""
    rows = []
    for loc, modified in entries:
        lastmod = f"<lastmod>{modified.strftime('%Y-%m-%d')}</lastmod>" if modified else ""
        rows.append(f"<{child}><loc>{xml_escape(loc)}</loc>{lastmod}</{child}>")
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<{root} xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{"".join(rows)}</{root}>')
    return Response(body, media_type="application/xml", headers={"Cache-Control": SITEMAP_CACHE})


REMOVED_CACHE = "public, max-age=0, s-maxage=300"


def removed_page(request: Request, novel=None, *, info_only=False, official_url=None) -> Response:
    """410 Gone for a work taken down for copyright reasons (app/rights.py).

    JSON for the API, a short page for a browser. The title is not repeated: a removed work should
    not keep being advertised under its name."""
    headers = {"Cache-Control": REMOVED_CACHE, "X-Robots-Tag": "noindex"}
    message = ("Nội dung chương của truyện này không hiển thị tại đây vì chưa đủ quyền đăng."
               if info_only else "Tác phẩm này đã được gỡ khỏi trang theo yêu cầu bản quyền.")
    if request.url.path.startswith("/api/") or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"detail": message, "removed": True}, status_code=410, headers=headers)
    return templates.TemplateResponse(request=request, name="removed.html", status_code=410, headers=headers, context={
        "title": "Nội dung không còn hiển thị" if info_only else "Tác phẩm đã được gỡ", "message": message,
        "info_url": novel_path(novel) if info_only and novel is not None else None,
        "official_url": official_url})


async def gone_unless(request: Request, db, novel, *, need_text=False):
    """None when the novel may be served; otherwise the 410 response to return instead."""
    if novel is None:
        return None
    if not rights.is_listed(novel):
        return removed_page(request)
    if need_text and not rights.is_readable(novel):
        return removed_page(request, novel, info_only=True, official_url=await rights.official_url(db, novel.id))
    return None


def legal_page_view(page: str):
    async def view(request: Request):
        title, sections = legal.PAGES[page]
        email = config.CONTACT_EMAIL or "(địa chỉ email liên hệ chưa được cấu hình)"
        fill = lambda text: text.replace("{site}", config.SITE_NAME).replace("{email}", email)  # noqa: E731
        return templates.TemplateResponse(request=request, name="legal.html", context={
            "title": title, "sections": [(fill(heading), fill(body)) for heading, body in sections]})
    return view


CLAIM_LIMITS = ((3, 3600), (10, 86400))  # (claims, seconds) per visitor


@router.get("/ban-quyen", response_class=HTMLResponse)
async def rights_claim_view(request: Request, url: Optional[str] = Query(default=None, max_length=500)):
    """Public copyright-claim form. A claim lands in the admin's queue (/admin/ban-quyen)."""
    prefill = url if url and url.startswith(("https://", "http://", "/")) else ""
    if prefill.startswith("/"):
        prefill = site_base(request) + prefill
    return templates.TemplateResponse(request=request, name="rights_claim.html", context={
        "prefill_url": prefill, "contact_email": config.CONTACT_EMAIL})


@router.post("/api/rights/claims")
async def rights_claim_endpoint(payload: RightsClaimCreate, request: Request, db: AsyncSession = Depends(get_db)):
    actor = request.state.actor_key
    if payload.website.strip():
        return {"status": "received", "id": 0}  # honeypot: answer like a success, store nothing
    for index, (limit, seconds) in enumerate(CLAIM_LIMITS):
        if not request.app.state.rate_limiter.allow(f"claim{index}:{actor}", limit, seconds):
            raise HTTPException(429, "Bạn đã gửi nhiều khiếu nại. Vui lòng chờ rồi thử lại, hoặc gửi email.",
                                headers={"Retry-After": str(seconds)})
    if not payload.good_faith:
        raise HTTPException(400, "Vui lòng xác nhận rằng thông tin bạn gửi là chính xác.")
    if not await turnstile.verify(payload.turnstile_token, request.state.actor_ip):
        raise HTTPException(400, "Không xác minh được bạn là người thật. Vui lòng tải lại trang và thử lại.")
    try:
        claim = await rights.create_claim(db, payload.model_dump(), actor)
    except ValueError as error:
        raise HTTPException(400, str(error))
    logger.warning("Copyright claim #%s received for novel %s", claim.id, claim.novel_id)
    return {"status": "received", "id": claim.id, "matched": claim.novel_id is not None}


# One explicit route per page (never a catch-all "/{page}", which would shadow every route added after it).
for _slug in legal.PAGES:
    router.add_api_route(f"/{_slug}", legal_page_view(_slug), methods=["GET"], response_class=HTMLResponse, include_in_schema=False)


@router.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def robots_txt(request: Request):
    # AI training crawlers are refused outright (config.BLOCKED_BOTS, app/delivery.py);
    # this tells the polite ones to stop asking.
    blocked = [line for bot in config.BLOCKED_BOTS for line in (f"User-agent: {bot}", "Disallow: /", "")]
    body = "\n".join([
        *blocked,
        "User-agent: *",
        "Disallow: /admin",
        "Disallow: /api/",
        "Disallow: /tim-kiem",
        "Disallow: /novel/*/export/",
        "",
        f"Sitemap: {site_base(request)}/sitemap.xml",
        "",
    ])
    return Response(body, media_type="text/plain", headers={"Cache-Control": SITEMAP_CACHE})


@router.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_index(request: Request, db: AsyncSession = Depends(get_db)):
    base = site_base(request)
    ids = (await db.execute(
        select(Novel.id).where(Novel.translated_chapters > 0, rights.readable()).order_by(Novel.id)
        .limit(MAX_SITEMAP_URLS - 1))).scalars().all()
    entries = [(f"{base}/sitemap/pages.xml", None), (f"{base}/sitemap/novels.xml", None)] + [(f"{base}/sitemap/novel/{i}.xml", None) for i in ids]
    return xml_document("sitemapindex", entries, "sitemap")


@router.api_route("/sitemap/pages.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_pages(request: Request):
    """Pages that exist whether or not anything is translated yet, so the index is never an empty shell."""
    base = site_base(request)
    paths = ["/", "/tim-qua-video", "/tim-theo-y-tuong", "/truyen-ai", "/the-loai", "/bang-xep-hang"] + [f"/the-loai/{slug}" for slug, *_ in catalog.GENRES] \
        + [f"/{slug}" for slug in legal.ORDER]
    return xml_document("urlset", [(base + path, None) for path in paths], "url")


@router.api_route("/sitemap/novels.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_novels(request: Request, db: AsyncSession = Depends(get_db)):
    base = site_base(request)
    rows = (await db.execute(
        select(Novel.id, Novel.title, Novel.title_vi, Novel.updated_at).where(Novel.translated_chapters > 0, rights.listed())
        .order_by(Novel.id).limit(MAX_SITEMAP_URLS))).all()
    return xml_document("urlset", [(base + novel_path(row), row.updated_at) for row in rows], "url")


@router.api_route("/sitemap/novel/{novel_id}.xml", methods=["GET", "HEAD"], include_in_schema=False)
async def sitemap_novel_chapters(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel = (await db.execute(select(Novel.id, Novel.title, Novel.title_vi, Novel.visibility)
                              .where(Novel.id == novel_id))).first()
    if novel is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if not rights.is_readable(novel):
        return Response(status_code=410, headers={"Cache-Control": REMOVED_CACHE})
    base = site_base(request)
    # Only chapters a reader can actually read: an untranslated chapter shows the
    # Chinese source and is marked noindex, so it must not be advertised.
    rows = (await db.execute(
        select(Chapter.chapter_index, Chapter.translated_at)
        .where(Chapter.novel_id == novel_id, Chapter.status == "completed", Chapter.content_vi.isnot(None))
        .order_by(Chapter.chapter_index).limit(MAX_SITEMAP_URLS))).all()
    return xml_document(
        "urlset", [(base + chapter_path(novel, row.chapter_index), row.translated_at) for row in rows], "url")


HOME_STORIES = 8


@router.get("/", response_class=HTMLResponse)
async def index_view(request: Request, db: AsyncSession = Depends(get_db)):
    """Trang chủ: ô dán link video là trung tâm, rồi tìm theo ý tưởng, rồi vài truyện AI viết mới nhất.

    Chỉ truyện đọc được ngay tại đây mới lên trang chủ (``translated_chapters > 0``). Truyện chỉ có thông tin
    mô tả vẫn tìm được ở /tim-kiem, thể loại và bảng xếp hạng, nhưng không phải là bộ mặt của trang.
    """
    stories = (await db.scalars(
        select(Novel).where(rights.readable(), Novel.translated_chapters > 0)
        .order_by(Novel.updated_at.desc(), Novel.id.desc()).limit(HOME_STORIES))).all()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=library_context(stories=stories),
    )


@router.get("/truyen-ai", response_class=HTMLResponse)
async def ai_stories_view(request: Request, page: int = Query(1, ge=1, le=1000),
                          db: AsyncSession = Depends(get_db)):
    """Truyện do AI tự viết, đọc được ngay trên web: nổi bật ở trang đầu, rồi cả danh sách."""
    query = (select(Novel).where(rights.readable(), Novel.translated_chapters > 0)
             .order_by(Novel.updated_at.desc(), Novel.id.desc()))
    novels, total = await paginate(db, query, page)
    featured = await featured_novels(db) if page == 1 else []
    return templates.TemplateResponse(
        request=request, name="ai_stories.html",
        context=library_context(novels=novels, total=total, page=page, page_size=PAGE_SIZE,
                                page_url="/truyen-ai?page=__PAGE__", featured=featured))


@router.api_route("/ads.txt", methods=["GET", "HEAD"], include_in_schema=False)
async def ads_txt():
    """Tệp ads.txt cho AdSense; chỉ có khi quảng cáo đang bật (docs/ADS.md)."""
    if not (config.ADS_ENABLED and config.ADS_SLOTS):
        raise HTTPException(status_code=404, detail="Không có.")
    publisher = config.ADSENSE_CLIENT.removeprefix("ca-")
    return Response(f"google.com, {publisher}, DIRECT, f08c47fec0942fa0\n", media_type="text/plain",
                    headers={"Cache-Control": "public, max-age=3600"})


FEATURED_LIMIT = 5


async def featured_novels(db: AsyncSession) -> list[dict]:
    """Stories for the home page hero: only ones a reader can open in Vietnamese right now.

    Each entry carries the first chapter that has Vietnamese text, so "Đọc ngay" never
    lands on a Chinese chapter, and the genre name, since the page avoids custom filters.
    """
    novels = (await db.execute(
        select(Novel).where(rights.readable(), Novel.translated_chapters > 0)
        .order_by(Novel.translated_chapters.desc(), Novel.request_count.desc(), Novel.id)
        .limit(FEATURED_LIMIT))).scalars().all()
    if not novels:
        return []
    first = dict((await db.execute(
        select(Chapter.novel_id, func.min(Chapter.chapter_index))
        .where(Chapter.novel_id.in_([novel.id for novel in novels]), *readable_chapter())
        .group_by(Chapter.novel_id))).all())
    return [{"novel": novel, "genre": catalog.BY_SLUG.get(novel.category or "", {}).get("name"),
             "read_index": first[novel.id]}
            for novel in novels if novel.id in first]


def readable_chapter():
    """Conditions for a chapter that has its Vietnamese text."""
    return (Chapter.status == "completed", Chapter.content_vi.isnot(None))


def moved(path: str, request: Request) -> RedirectResponse:
    """Permanent redirect that keeps the query string (?page=2)."""
    query = request.url.query
    return RedirectResponse(f"{path}?{query}" if query else path, status_code=301)


@router.get("/novel/{novel_id}", include_in_schema=False)
async def legacy_novel_url(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    """The id-only address the site used before readable URLs."""
    novel = await db.get(Novel, novel_id)
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel):
        return gone
    return moved(novel_path(novel), request)


@router.get("/novel/{novel_id}/chapter/{chapter_index}", include_in_schema=False)
async def legacy_chapter_url(novel_id: int, chapter_index: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel = await db.get(Novel, novel_id)
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=True):
        return gone
    return moved(chapter_path(novel, chapter_index), request)


@router.get("/truyen/{ref}", response_class=HTMLResponse)
async def novel_detail_view(ref: str, request: Request, page: int = Query(1, ge=1, le=10000),
                            db: AsyncSession = Depends(get_db)):
    novel_id = parse_novel_ref(ref)
    novel = await db.get(Novel, novel_id) if novel_id else None
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel):
        return gone
    if request.url.path != novel_path(novel):
        return moved(novel_path(novel), request)
    info_only = not rights.is_readable(novel)

    # Paginated: a 7,000-chapter novel rendered the whole catalogue into one
    # page, which measured 6 MB of HTML before this.
    chapter_total = int(await db.scalar(
        select(func.count(Chapter.id)).where(Chapter.novel_id == novel_id)) or 0)
    chapter_pages = max(1, -(-chapter_total // CHAPTERS_PER_PAGE))
    chapter_page = min(max(page, 1), chapter_pages)
    chapters_res = await db.execute(
        select(Chapter)
        .options(load_only(Chapter.id, Chapter.novel_id, Chapter.chapter_index,
                           Chapter.chapter_title_raw, Chapter.chapter_title_vi, Chapter.status, Chapter.kind))
        .where(Chapter.novel_id == novel_id).order_by(Chapter.chapter_index)
        .limit(CHAPTERS_PER_PAGE).offset((chapter_page - 1) * CHAPTERS_PER_PAGE)
    )
    chapters = chapters_res.scalars().all()
    if info_only:
        # Info page only: the chapter list would point at 410s.
        chapters, chapter_total, chapter_pages, chapter_page = [], 0, 1, 1

    comments_res = await db.execute(
        select(Comment).where(Comment.novel_id == novel_id, Comment.hidden.is_(False)).order_by(desc(Comment.created_at)).limit(50)
    )
    comments = comments_res.scalars().all()
    # "Đọc từ đầu" opens the first chapter a reader can read in Vietnamese, not chapter 1 in Chinese.
    first_translated = (await db.execute(
        select(Chapter.chapter_index, Chapter.chapter_title_vi)
        .where(Chapter.novel_id == novel_id, *readable_chapter())
        .order_by(Chapter.chapter_index).limit(1))).first()
    await record_view(db, request, novel_id)

    return templates.TemplateResponse(
        request=request,
        name="novel_detail.html",
        context={
            "novel": novel,
            "first_translated": first_translated,
            "chapters": chapters,
            "comments": comments,
            "chapter_total": chapter_total,
            "chapter_page": chapter_page,
            "chapter_pages": chapter_pages,
            "chapters_per_page": CHAPTERS_PER_PAGE,
            "rights_info_only": info_only,
            "official_url": await rights.official_url(db, novel_id) if info_only else None,
            "jsonld": [
                script_safe(book_jsonld(novel, site_base(request))),
                script_safe(breadcrumb_jsonld(
                    site_base(request), [("Trang chủ", "/"), (novel.title_vi or novel.title, novel_path(novel))])),
            ],
        }
    )


@router.get("/truyen/{ref}/chuong-{chapter_index}", response_class=HTMLResponse)
async def chapter_reader_view(ref: str, chapter_index: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_id = parse_novel_ref(ref)
    novel = await db.get(Novel, novel_id) if novel_id else None
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=True):
        return gone
    if request.url.path != chapter_path(novel, chapter_index):
        return moved(chapter_path(novel, chapter_index), request)

    # Every byte read from Neon counts against its 5 GB/month of transfer, and this is the
    # most-visited page. The Chinese text is only shown when SHOW_RAW_TEXT is on, and the
    # previous/next chapters only lend their number to a link: before this, one page read
    # three full chapters (both languages) to show one.
    chapter_query = select(Chapter).where(Chapter.novel_id == novel_id, Chapter.chapter_index == chapter_index)
    if not config.SHOW_RAW_TEXT:
        chapter_query = chapter_query.options(defer(Chapter.content_raw, raiseload=True))
    chapter = (await db.execute(chapter_query)).scalar_one_or_none()
    if not chapter:
        raise HTTPException(status_code=404, detail="Không tìm thấy chương này.")

    # With the Chinese text hidden, "next chapter" skips chapters that only have the source text:
    # landing on an empty page was the most common dead end while reading.
    readable = () if config.SHOW_RAW_TEXT else readable_chapter()
    # Links only need the number and title: loading both texts of two more chapters per view
    # used most of Neon's free 5 GB of transfer a month (docs/CHIU_TAI.md).
    neighbour = load_only(Chapter.id, Chapter.novel_id, Chapter.chapter_index, Chapter.chapter_title_vi,
                          Chapter.chapter_title_raw, Chapter.status, raiseload=True)
    prev_res = await db.execute(
        select(Chapter).options(neighbour)
        .where(Chapter.novel_id == novel_id, Chapter.chapter_index < chapter_index, *readable)
        .order_by(Chapter.chapter_index.desc()).limit(1)
    )
    prev_chapter = prev_res.scalar_one_or_none()

    next_res = await db.execute(
        select(Chapter).options(neighbour)
        .where(Chapter.novel_id == novel_id, Chapter.chapter_index > chapter_index, *readable)
        .order_by(Chapter.chapter_index).limit(1)
    )
    next_chapter = next_res.scalar_one_or_none()

    # The drawer builds itself from /api/novels/{id}/chapters, so loading the
    # catalogue here fetched thousands of rows the template never read -- on the
    # most-visited page of a reading site.

    comments_res = await db.execute(
        select(Comment).where(Comment.novel_id == novel_id, Comment.chapter_index == chapter_index, Comment.hidden.is_(False)).order_by(desc(Comment.created_at)).limit(30)
    )
    comments = comments_res.scalars().all()
    await record_view(db, request, novel_id)

    return templates.TemplateResponse(
        request=request,
        name="reader.html",
        context={
            "novel": novel,
            "chapter": chapter,
            "prev_chapter": prev_chapter,
            "next_chapter": next_chapter,
            "comments": comments,
            "jsonld": [script_safe(breadcrumb_jsonld(site_base(request), [
                ("Trang chủ", "/"), (novel.title_vi or novel.title, novel_path(novel)),
                (chapter.chapter_title_vi or chapter.chapter_title_raw, chapter_path(novel, chapter_index))]))],
        }
    )


@router.get("/api/novels/{novel_id}/chapters")
async def get_novel_chapters_api(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_res = await db.execute(select(Novel).where(Novel.id == novel_id))
    novel = novel_res.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=True):
        return gone

    chapters_res = await db.execute(
        select(Chapter.chapter_index, Chapter.chapter_title_vi, Chapter.chapter_title_raw, Chapter.status)
        .where(Chapter.novel_id == novel_id)
        .order_by(Chapter.chapter_index)
    )
    # One resolved title, not three overlapping ones: the reader drawer only
    # ever shows the fallback chain, and a 7,000-chapter novel sent ~950 KB.
    return [
        {
            "index": row[0],
            "title": row[1] or row[2] or f"Chương {row[0]}",
            "status": row[3] or "pending"
        }
        for row in chapters_res.all()
    ]


@router.post("/api/novels/{novel_id}/favorite")
async def toggle_favorite_endpoint(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_res = await db.execute(select(Novel).where(Novel.id == novel_id))
    novel = novel_res.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel):
        return gone

    await count_interaction(db, request, Novel, novel_id, "favorite_count", daily=False)
    await db.refresh(novel)
    return {
        "status": "success",
        "favorite_count": novel.favorite_count,
        "message": f"Đã thêm '{novel.title_vi or novel.title}' vào tủ truyện"
    }


@router.post("/api/novels/{novel_id}/request-translation")
async def request_translation_endpoint(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_res = await db.execute(select(Novel).where(Novel.id == novel_id))
    novel = novel_res.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=True):
        return gone

    await count_interaction(db, request, Novel, novel_id, "request_count", daily=True)
    await db.refresh(novel)
    return {
        "status": "success",
        "request_count": novel.request_count,
        "message": "Đã ghi nhận, cảm ơn bạn. Truyện nhiều người xin sẽ được dịch trước."
    }


@router.get("/api/novels/{novel_id}/comments")
async def get_comments_endpoint(novel_id: int, request: Request, response: Response, chapter_index: Optional[int] = None,
                                db: AsyncSession = Depends(get_db)):
    # Comments change by the minute; the CDN must not keep an old list.
    response.headers["Cache-Control"] = "no-store"
    if gone := await gone_unless(request, db, await db.get(Novel, novel_id), need_text=chapter_index is not None):
        return gone
    query = select(Comment).where(Comment.novel_id == novel_id, Comment.hidden.is_(False))
    if chapter_index is not None:
        query = query.where(Comment.chapter_index == chapter_index)
    query = query.order_by(desc(Comment.created_at)).limit(50)
    res = await db.execute(query)
    comments = res.scalars().all()

    return [
        {
            "id": c.id,
            "user_name": c.user_name,
            "user_avatar": c.user_avatar,
            "content": c.content,
            "likes": c.likes,
            "created_at": c.created_at.strftime("%H:%M %d/%m/%Y"),
            "chapter_index": c.chapter_index,
            "parent_id": c.parent_id,
            "is_guest": c.user_id is None and c.user_name != DELETED_NAME,
        }
        for c in comments
    ]


@router.post("/api/csp-report", include_in_schema=False)
async def csp_report(request: Request):
    """Receives Content-Security-Policy-Report-Only violations; logged, never stored."""
    if request.app.state.rate_limiter.allow(f"csp:{request.state.actor_key}", 30, 60):
        try:
            report = (await request.json()).get("csp-report", {})
            logger.warning("CSP report: %s blocked=%s page=%s", str(report.get("violated-directive", ""))[:80],
                           str(report.get("blocked-uri", ""))[:120], str(report.get("document-uri", ""))[:120])
        except (ValueError, AttributeError):
            pass
    return Response(status_code=204)


DELETED_NAME = "Người dùng đã xoá"
COMMENT_LIMITS = ((3, 60), (20, 3600))  # (comments, seconds) per visitor
DUPLICATE_WINDOW = datetime.timedelta(minutes=10)


@router.post("/api/novels/{novel_id}/comments")
async def post_comment_endpoint(novel_id: int, payload: CommentCreate, request: Request, db: AsyncSession = Depends(get_db)):
    novel = await db.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(404, "Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=payload.chapter_index is not None):
        return gone
    if payload.chapter_index is not None:
        chapter = await db.scalar(select(Chapter.id).where(Chapter.novel_id == novel_id, Chapter.chapter_index == payload.chapter_index))
        if chapter is None:
            raise HTTPException(404, "Không tìm thấy chương.")
    content = comment_guard.clean_text(payload.content)
    if not content:
        raise HTTPException(status_code=400, detail="Bạn chưa viết gì trong bình luận.")
    actor = request.state.actor_key

    if payload.website.strip():
        # A person never sees the honeypot field. Answer like a success so the bot learns nothing.
        return {"status": "success", "id": 0, "user_name": payload.user_name, "user_avatar": payload.user_avatar,
                "content": content, "likes": 0, "created_at": "Vừa xong", "chapter_index": payload.chapter_index}
    for index, (limit, seconds) in enumerate(COMMENT_LIMITS):
        if not request.app.state.rate_limiter.allow(f"comment{index}:{actor}", limit, seconds):
            raise HTTPException(429, "Bạn bình luận hơi nhanh, đợi chút rồi gửi tiếp nhé.",
                                headers={"Retry-After": str(seconds)})
    if not await turnstile.verify(payload.turnstile_token, request.state.actor_ip):
        raise HTTPException(400, "Không xác minh được bạn là người thật. Vui lòng tải lại trang và thử lại.")
    if comment_guard.too_many_links(content):
        raise HTTPException(400, "Bình luận chứa quá nhiều đường dẫn.")

    # A signed-in reader's comments carry the account's name, so nobody can post as someone else.
    reader = getattr(request.state, "current_user", None)
    if reader is not None:
        name, avatar = reader.display_name or reader.username, reader.avatar or payload.user_avatar
    else:
        name = comment_guard.clean_name(payload.user_name) or "Bạn đọc"
        avatar = payload.user_avatar or "🧙‍♂️"
        if comment_guard.is_reserved_name(name, config.ADMIN_USERNAME):
            raise HTTPException(400, "Tên này dành riêng cho ban quản trị. Vui lòng chọn tên khác.")

    parent_id = None
    if payload.parent_id is not None:
        parent = await db.get(Comment, payload.parent_id)
        if (parent is None or parent.hidden or parent.novel_id != novel_id or parent.parent_id is not None
                or parent.chapter_index != payload.chapter_index):
            raise HTTPException(404, "Không tìm thấy bình luận để trả lời.")
        parent_id = parent.id

    since = datetime.datetime.utcnow() - DUPLICATE_WINDOW
    repeated = await db.scalar(select(Comment.id).where(
        Comment.actor_key == actor, Comment.content == content, Comment.created_at >= since).limit(1))
    if repeated is not None:
        raise HTTPException(409, "Bạn vừa gửi đúng bình luận này rồi.")

    comment = Comment(
        novel_id=novel_id,
        chapter_index=payload.chapter_index,
        user_name=name,
        user_avatar=avatar,
        content=content,
        likes=0,
        actor_key=actor,
        user_id=reader.id if reader is not None else None,
        parent_id=parent_id,
        created_at=datetime.datetime.utcnow()
    )
    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    return {
        "status": "success",
        "id": comment.id,
        "user_name": comment.user_name,
        "user_avatar": comment.user_avatar,
        "content": comment.content,
        "likes": comment.likes,
        "created_at": "Vừa xong",
        "chapter_index": comment.chapter_index,
        "parent_id": comment.parent_id,
        "is_guest": reader is None,
    }


@router.post("/api/comments/{comment_id}/report")
async def report_comment_endpoint(comment_id: int, payload: CommentReportRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """A reader flags a comment for the admin. One report per visitor per comment; nothing is hidden automatically."""
    comment = await db.get(Comment, comment_id)
    if comment is None or comment.hidden:
        raise HTTPException(404, "Bình luận này không còn nữa.")
    if not request.app.state.rate_limiter.allow(f"report:{request.state.actor_key}", 10, 3600):
        raise HTTPException(429, "Bạn báo cáo quá nhiều. Vui lòng thử lại sau.")
    inserted = await db.execute(dialect_insert(CommentReport).values(
        comment_id=comment_id, actor_key=request.state.actor_key, reason=comment_guard.clean_text(payload.reason)[:100] or None,
        created_at=datetime.datetime.utcnow()).on_conflict_do_nothing(index_elements=["comment_id", "actor_key"]))
    await db.commit()
    return {"status": "success", "new": bool(inserted.rowcount)}


@router.post("/api/comments/{comment_id}/like")
async def like_comment_endpoint(comment_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Comment).where(Comment.id == comment_id))
    comment = res.scalar_one_or_none()
    if not comment or comment.hidden:
        raise HTTPException(status_code=404, detail="Bình luận này không còn nữa.")

    await count_interaction(db, request, Comment, comment_id, "likes", daily=False)
    await db.refresh(comment)
    return {"status": "success", "likes": comment.likes}


class RatingRequest(BaseModel):
    stars: int = Field(..., ge=1, le=5)


@router.post("/api/novels/{novel_id}/rating")
async def rate_novel_endpoint(novel_id: int, payload: RatingRequest, request: Request,
                              user=Depends(require_user), db: AsyncSession = Depends(get_db)):
    """One rating per reader account; sending another changes it. Totals are kept on the novel."""
    check_origin(request)
    novel = await db.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(404, "Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel):
        return gone
    previous = await db.get(NovelRating, (novel_id, user.id))
    if previous is None:
        db.add(NovelRating(novel_id=novel_id, user_id=user.id, stars=payload.stars))
        delta_sum, delta_count = payload.stars, 1
    else:
        delta_sum, delta_count = payload.stars - previous.stars, 0
        previous.stars = payload.stars
    await db.execute(update(Novel).where(Novel.id == novel_id).values(
        rating_sum=Novel.rating_sum + delta_sum, rating_count=Novel.rating_count + delta_count))
    await db.commit()
    novel = await db.scalar(select(Novel).where(Novel.id == novel_id).execution_options(populate_existing=True))
    return {"status": "success", "stars": payload.stars, "rating_sum": novel.rating_sum, "rating_count": novel.rating_count,
            "average": round(novel.rating_sum / novel.rating_count, 2) if novel.rating_count else None}


@router.get("/api/novels/{novel_id}/download")
@router.get("/novel/{novel_id}/export/{export_format}")
async def download_novel_endpoint(
    novel_id: int, request: Request, export_format: Optional[str] = None,
    format: str = Query("epub", pattern="^(epub|txt)$"),
    start: Optional[int] = Query(None, ge=1), end: Optional[int] = Query(None, ge=1),
    lang: str = Query("vi", pattern="^(vi|raw)$"), db: AsyncSession = Depends(get_db),
):
    actual_format = export_format or format
    if actual_format not in {"txt", "epub"}:
        raise HTTPException(422, "Định dạng file không đúng.")
    if start and end and end < start:
        raise HTTPException(422, "Khoảng chương bạn chọn chưa đúng.")
    if lang == "raw" and not config.SHOW_RAW_TEXT:
        raise HTTPException(422, "Chỉ có thể tải bản dịch tiếng Việt.")
    if not request.app.state.rate_limiter.allow(f"download:{request.state.actor_key}", 5, 60):
        raise HTTPException(429, "Bạn vừa tải xong, đợi chút rồi tải tiếp nhé.")
    novel = await db.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(404, "Không tìm thấy truyện.")
    if gone := await gone_unless(request, db, novel, need_text=True):
        return gone
    query = select(Chapter).where(Chapter.novel_id == novel_id)
    if start:
        query = query.where(Chapter.chapter_index >= start)
    if end:
        query = query.where(Chapter.chapter_index <= end)
    chapters = list((await db.scalars(query.order_by(Chapter.chapter_index).limit(config.MAX_EXPORT_CHAPTERS + 1))).all())
    if not chapters:
        raise HTTPException(404, "Không có chương nào trong khoảng bạn chọn.")
    if len(chapters) > config.MAX_EXPORT_CHAPTERS:
        raise HTTPException(422, f"Mỗi lần tải được tối đa {config.MAX_EXPORT_CHAPTERS} chương.")
    if sum(len(c.content_raw or "") + len(c.content_vi or "") for c in chapters) > 15_000_000:
        raise HTTPException(422, "Khoảng chương dài quá, bạn chia làm vài lần tải nhé.")
    exporter = export_to_txt if actual_format == "txt" else export_to_epub
    try:
        async with export_slots:
            filepath = await asyncio.to_thread(exporter, novel, chapters, start or chapters[0].chapter_index, end or chapters[-1].chapter_index, lang)
    except ValueError:
        raise HTTPException(409, "Trong khoảng bạn chọn có chương chưa dịch. Bạn chọn khoảng khác, hoặc tải bản tiếng Trung.")
    return FileResponse(filepath, filename=filepath.name, media_type="text/plain; charset=utf-8" if actual_format == "txt" else "application/epub+zip")


export_slots = asyncio.Semaphore(2)


async def count_interaction(db, request, model, entity_id, field, daily):
    period = utcnow().date().isoformat() if daily else "once"
    key = keyed_hash(f"{request.state.actor_key}:{model.__tablename__}:{entity_id}:{field}:{period}")
    inserted = await db.execute(dialect_insert(Interaction).values(key=key).on_conflict_do_nothing(index_elements=["key"]))
    if inserted.rowcount:
        await db.execute(update(model).where(model.id == entity_id).values({field: func.coalesce(getattr(model, field), 0) + 1}))
    await db.commit()
    return bool(inserted.rowcount)


async def record_view(db, request, novel_id):
    """Count a reader once per novel per day, in the total and in the per-day table behind the 7/30-day charts."""
    if view_counter.enabled():
        view_counter.batcher.add(request.state.actor_key, novel_id)
        return
    if await count_interaction(db, request, Novel, novel_id, "view_count", daily=True):
        today = utcnow().date()
        statement = dialect_insert(NovelDailyView).values(novel_id=novel_id, day=today, views=1)
        await db.execute(statement.on_conflict_do_update(index_elements=["novel_id", "day"],
                                                         set_={"views": NovelDailyView.views + 1}))
        await db.commit()


@router.post("/api/views/{novel_id}", status_code=204, include_in_schema=False)
async def view_beacon(novel_id: int, request: Request):
    """One reader for one novel today, sent by pages that the app did not render.

    Pages exported to Cloudflare (scripts/export_static.py) never reach the app, so a small
    script on them reports the visit here. With VIEW_FLUSH_SECONDS set this touches no
    database at all; the counts are written in one batch later.
    """
    if not 0 < novel_id < 2**31:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    if view_counter.enabled():
        view_counter.batcher.add(request.state.actor_key, novel_id)
        return Response(status_code=204)
    async with AsyncSessionLocal() as db:
        if await db.get(Novel, novel_id) is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
        await record_view(db, request, novel_id)
    return Response(status_code=204)


# --- Library: rankings, search, genres --------------------------------------

PAGE_SIZE = 24


async def paginate(db, query, page):
    total = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = (await db.scalars(query.limit(PAGE_SIZE).offset((page - 1) * PAGE_SIZE))).all()
    return rows, int(total or 0)


async def genre_counts(db):
    rows = (await db.execute(select(Novel.category, func.count(Novel.id)).where(rights.listed()).group_by(Novel.category))).all()
    return {row[0]: row[1] for row in rows}


def library_context(**extra):
    return {"genres": catalog.GENRES, "status_labels": catalog.STATUS_LABELS,
            "idea_search_enabled": bool(config.JEV_API_KEY), **extra}


# --- Default covers -------------------------------------------------------------

@router.get("/covers/default/{novel_id}.svg", include_in_schema=False)
async def default_cover(novel_id: int, db: AsyncSession = Depends(get_db)):
    from app.covers import default_cover_svg
    row = (await db.execute(select(Novel.title, Novel.title_vi).where(Novel.id == novel_id, rights.listed())))\
        .one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    title, title_vi = row
    svg = default_cover_svg(novel_id, title_vi or title, title if title_vi and title_vi != title else None)
    # Text only, every value escaped, no script or external reference (see app/covers.py).
    return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


# --- Progressive web app ------------------------------------------------------

@router.get("/manifest.webmanifest", include_in_schema=False)
@router.get("/site.webmanifest", include_in_schema=False)
async def web_manifest():
    return JSONResponse({
        "name": "Tìm Truyện", "short_name": "Tìm Truyện", "lang": "vi", "dir": "ltr",
        "description": "Tìm truyện hay và đọc bản tiếng Việt, trên web hay ngay trên điện thoại.",
        "start_url": "/?source=pwa", "scope": "/", "display": "standalone",
        "background_color": "#0b1120", "theme_color": "#0b1120",
        # Android: "Chia sẻ" một video TikTok/YouTube sang Tìm Truyện mở thẳng trang tìm qua video.
        "share_target": {"action": "/tim-qua-video", "method": "GET",
                         "params": {"title": "title", "text": "text", "url": "url"}},
        "icons": [
            {"src": "/static/brand/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/brand/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/brand/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
    }, media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=86400"})


# Browsers and chat apps ask for these at the site root whatever the page says.
BRAND_FILES = {"/favicon.ico": ("favicon.ico", "image/x-icon"),
               "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png")}


@router.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
async def brand_icon(request: Request):
    name, media_type = BRAND_FILES[request.url.path]
    return FileResponse(config.BASE_DIR / "app" / "static" / "brand" / name, media_type=media_type,
                        headers={"Cache-Control": "public, max-age=604800"})


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    # Served from the root so it can control every page; revalidated each time so a new version rolls out.
    return FileResponse(config.BASE_DIR / "app" / "static" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@router.get("/offline", response_class=HTMLResponse, include_in_schema=False)
async def offline_page(request: Request):
    return templates.TemplateResponse(request=request, name="offline.html", context={})


@router.get("/tu-truyen", response_class=HTMLResponse)
async def shelf_view(request: Request):
    """The reader's shelf. The page is a shell: the lists come from this device's history and favourites."""
    response = templates.TemplateResponse(request=request, name="shelf.html", context=library_context())
    return response


@router.get("/api/library/lookup")
async def library_lookup(response: Response, ids: str = Query("", max_length=800), db: AsyncSession = Depends(get_db)):
    """Public facts the shelf needs for up to 100 novels: title, progress, link. No per-reader data."""
    response.headers["Cache-Control"] = "no-store"
    wanted = []
    for part in ids.split(","):
        if part.strip().isdigit() and 0 < int(part) <= 2_147_483_647 and int(part) not in wanted:
            wanted.append(int(part))
    wanted = wanted[:100]
    if not wanted:
        return {}
    rows = (await db.execute(select(Novel.id, Novel.title, Novel.title_vi, Novel.cover_url, Novel.total_chapters,
                                    Novel.translated_chapters).where(Novel.id.in_(wanted), rights.listed()))).all()
    return {str(row.id): {"title": row.title_vi or row.title, "cover": row.cover_url or "", "total": row.total_chapters or 0,
                          "translated": row.translated_chapters or 0, "path": novel_path(row)} for row in rows}


@router.get("/bang-xep-hang", response_class=HTMLResponse)
async def rankings_view(request: Request, board: str = Query("viet"), sort: str = Query(""),
                        page: int = Query(1, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    board = board if board in ("viet", "trung") else "viet"
    chosen, label, query = catalog.ranked_query(board, sort)
    query = query.where(rights.listed())
    novels, total = await paginate(db, query, page)
    window_totals = {}
    if chosen in catalog.WINDOWS and novels:
        views = catalog.window_views(catalog.WINDOWS[chosen])
        rows = await db.execute(select(views.c.novel_id, views.c.total).where(views.c.novel_id.in_([n.id for n in novels])))
        window_totals = {row.novel_id: int(row.total) for row in rows}
    # The source counters are a snapshot; show the reader how old they are.
    # The board only shows when some novel carries numbers from its source site.
    captured = await db.scalar(select(func.max(Novel.source_stats_at)).where(rights.listed()))
    return templates.TemplateResponse(request=request, name="rankings.html", context=library_context(
        novels=novels, total=total, page=page, page_size=PAGE_SIZE,
        board=board, sort=chosen, sort_label=label, captured_at=captured, window_totals=window_totals,
        vi_orderings=catalog.VI_ORDERINGS, cn_orderings=catalog.CN_ORDERINGS))


@router.get("/tim-kiem", response_class=HTMLResponse)
async def search_view(request: Request, q: str = Query("", max_length=100),
                      page: int = Query(1, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    term = q.strip()
    novels, total = [], 0
    if term:
        query = (select(Novel).where(catalog.search_filter(term), rights.listed())
                 .order_by(desc(Novel.view_count), desc(Novel.updated_at), Novel.id))
        novels, total = await paginate(db, query, page)
    return templates.TemplateResponse(request=request, name="search.html", context=library_context(
        novels=novels, total=total, page=page, page_size=PAGE_SIZE, term=term))


def get_jev():
    return JevClient()


IDEA_MESSAGES = {
    "disabled": "Tính năng tìm theo ý tưởng chưa được bật.",
    "empty_index": "Thư viện chưa được lập chỉ mục cho tìm theo ý tưởng.",
    "rate": "Bạn tìm hơi nhanh, vui lòng chờ một lát rồi thử lại.",
    "budget": "Hôm nay lượt tìm theo ý tưởng đã hết, mai thử lại nhé. Tìm theo tên vẫn dùng được.",
    "failed": "Dịch vụ AI đang bận, vui lòng thử lại sau ít phút.",
}


@router.get("/tim-theo-y-tuong", response_class=HTMLResponse)
async def idea_search_view(request: Request, q: str = Query("", max_length=300),
                           db: AsyncSession = Depends(get_db), jev: JevClient = Depends(get_jev)):
    """Find a novel from a vague memory of its plot.

    Every uncached call costs money, so it is rate limited per visitor and
    capped per day, and the page is kept out of search engines.
    """
    term = " ".join(q.split())
    novels, outcome, problem = [], None, None
    if term and not jev.api_key:
        problem = "disabled"
    elif term:
        if not request.app.state.rate_limiter.allow(f"idea:{request.state.actor_key}", 6, 60):
            problem = "rate"
        else:
            try:
                outcome = await semantic.find_by_idea(db, jev, term)
            except semantic.IdeaSearchUnavailable:
                problem = "budget"
            except JevError as exc:
                logger.warning("Idea search failed (%s)", exc)
                problem = "failed"
            else:
                if outcome.no_index:
                    problem = "empty_index"
                elif outcome.novel_ids:
                    found = {n.id: n for n in (await db.scalars(
                        select(Novel).where(Novel.id.in_(outcome.novel_ids), rights.listed()))).all()}
                    novels = [found[i] for i in outcome.novel_ids if i in found]
    return templates.TemplateResponse(request=request, name="idea_search.html", context=library_context(
        term=term, novels=novels, outcome=outcome, problem=IDEA_MESSAGES.get(problem)),
        headers={"X-Robots-Tag": "noindex, nofollow"})


def _shared_video_text(*parts: str) -> str:
    """Nút Chia sẻ trên điện thoại gửi link trong `url` hoặc lẫn trong `text`; lấy phần có link trước."""
    values = [" ".join((part or "").split()) for part in parts]
    for value in values:
        if "youtu" in value.lower() or "tiktok" in value.lower():
            return value[:2000]
    return next((value[:2000] for value in values if value), "")


@router.get("/tim-qua-video", response_class=HTMLResponse)
async def video_lookup_view(request: Request, url: str = Query("", max_length=2000),
                            text: str = Query("", max_length=2000), title: str = Query("", max_length=300)):
    """Dán link review truyện trên TikTok/YouTube để biết tên truyện (docs/TIM-TRUYEN-QUA-VIDEO.md mục 7).

    Trang chỉ là khung; kết quả do /api/lookup trả về và lookup.js vẽ bằng textContent.
    """
    prefill = _shared_video_text(url, text, title)
    headers = {"X-Robots-Tag": "noindex, nofollow"} if prefill else None
    return templates.TemplateResponse(request=request, name="video_lookup.html",
                                      context=library_context(
        prefill=prefill, meta_description="Xem review truyện trên TikTok, YouTube mà chưa biết tên? "
        "Dán link video để biết tên truyện và chỗ đọc tiếp."), headers=headers)


@router.get("/the-loai", response_class=HTMLResponse)
async def genre_index_view(request: Request, db: AsyncSession = Depends(get_db)):
    return templates.TemplateResponse(request=request, name="genres.html", context=library_context(
        counts=await genre_counts(db)))


@router.get("/the-loai/{slug}", response_class=HTMLResponse)
async def genre_view(request: Request, slug: str, page: int = Query(1, ge=1, le=200),
                     status: str = Query("", max_length=20), sort: str = Query("", max_length=20),
                     translated: int = Query(0, ge=0, le=1), db: AsyncSession = Depends(get_db)):
    genre = catalog.BY_SLUG.get(slug)
    if genre is None:
        raise HTTPException(status_code=404, detail="Không có thể loại này.")
    status = status if status in catalog.STATUS_LABELS else ""
    sort = sort if sort in catalog.GENRE_SORTS else "doc-nhieu"
    query = select(Novel).where(Novel.category == slug, rights.listed())
    if status:
        query = query.where(Novel.source_status == status)
    if translated:
        query = query.where(Novel.translated_chapters > 0)
    query = query.order_by(*catalog.GENRE_SORTS[sort][1], Novel.id)
    novels, total = await paginate(db, query, page)
    options = "".join(f"&{key}={value}" for key, value in (("status", status), ("sort", sort if sort != "doc-nhieu" else ""),
                                                          ("translated", translated or "")) if value)
    return templates.TemplateResponse(request=request, name="genre.html", context=library_context(
        novels=novels, total=total, page=page, page_size=PAGE_SIZE, genre=genre,
        status=status, sort=sort, translated=translated, sorts=catalog.GENRE_SORTS, filter_query=options))


@router.get("/api/novels/search")
async def search_api(q: str = Query("", max_length=100), db: AsyncSession = Depends(get_db)):
    """Backs the header suggestion box; capped so typing cannot scan the table."""
    term = q.strip()
    if len(term) < 2:
        return {"results": []}
    rows = (await db.scalars(select(Novel).where(catalog.search_filter(term), rights.listed())
                             .order_by(desc(Novel.view_count), Novel.id).limit(8))).all()
    return {"results": [{"id": n.id, "url": novel_path(n), "title": n.title_vi or n.title, "title_raw": n.title,
                         "author": n.author, "cover_url": n.cover_url,
                         "genre": catalog.genre_name(n.category),
                         "total_chapters": n.total_chapters,
                         "translated_chapters": n.translated_chapters} for n in rows]}
