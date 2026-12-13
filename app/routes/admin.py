import asyncio
import datetime
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, func, desc
from sqlalchemy.orm import load_only

from app import config
from app.auth import require_admin, keyed_hash, utcnow
from app.database import get_db, AsyncSessionLocal, dialect_insert
from app.models import Novel, Chapter, Glossary, SystemSetting, Comment, CommentReport, Interaction
from app import proposals
from app.schemas import (ChapterKindRequest, ProposalImportRequest, ProposalReviewRequest, CrawlRequest, TranslateRequest, BatchTranslateRequest, SyncConfigRequest, GlossaryCreate, DiscoverHotRequest, CommentCreate)
from app.crawler import get_crawler
from app.crawler.auto_updater import auto_updater
from app.crawler.identity import work_key
from app.crawler.cleaner import KIND_LABELS, classify_chapter, clean_content
from app.crawler.sync_store import merge_catalog
from app import data_check
from app.translator import translation_manager
from app.translator.batch_manager import batch_manager
from app.exporters import export_to_txt, export_to_epub
from app.web import templates

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_admin)])


@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard_view(request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Novel).order_by(desc(Novel.request_count), desc(Novel.updated_at)))
    novels = result.scalars().all()

    total_chapters = sum(n.total_chapters for n in novels)
    total_translated = sum(n.translated_chapters for n in novels)

    return templates.TemplateResponse(
        request=request,
        name="admin/admin_dashboard.html",
        context={
            "novels": novels,
            "total_chapters_all": total_chapters,
            "total_translated_all": total_translated,
            "auto_updater_stats": auto_updater.last_sync_stats,
            "auto_updater_enabled": auto_updater.is_enabled,
            "auto_updater_interval": auto_updater.interval_seconds // 60,
            "sync_logs": auto_updater.sync_logs[-20:],
            "batch_status": await batch_manager.get_status(),
        }
    )


@router.get("/admin/novel/{novel_id}", response_class=HTMLResponse)
async def admin_novel_translate_view(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_res = await db.execute(select(Novel).where(Novel.id == novel_id))
    novel = novel_res.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")

    chapters_res = await db.execute(
        select(Chapter).where(Chapter.novel_id == novel_id).order_by(Chapter.chapter_index)
    )
    chapters = chapters_res.scalars().all()

    glossaries_res = await db.execute(
        select(Glossary).where((Glossary.novel_id == novel_id) | (Glossary.novel_id.is_(None)))
    )
    glossaries = glossaries_res.scalars().all()

    return templates.TemplateResponse(
        request=request,
        name="admin/admin_novel_translate.html",
        context={
            "novel": novel,
            "chapters": chapters,
            "glossaries": glossaries,
        }
    )


@router.get("/api/admin/batch-translate/status")
async def get_batch_status():
    return await batch_manager.get_status()


@router.post("/api/admin/batch-translate/start")
async def start_batch_translate(payload: BatchTranslateRequest):
    res = await batch_manager.start_batch(
        novel_ids=payload.novel_ids,
        policy=payload.policy,
        concurrency=payload.concurrency,
        chapters_per_novel=payload.chapters_per_novel
    )
    return res


@router.post("/api/admin/batch-translate/pause")
async def pause_batch_translate():
    batch_manager.pause()
    return {"status": "paused", "message": "Đã tạm dừng tiến trình dịch hàng loạt."}


@router.post("/api/admin/batch-translate/resume")
async def resume_batch_translate():
    batch_manager.resume()
    return {"status": "resumed", "message": "Đã tiếp tục tiến trình dịch hàng loạt."}


@router.post("/api/admin/batch-translate/stop")
async def stop_batch_translate():
    batch_manager.stop()
    return {"status": "stopped", "message": "Đã hủy bỏ toàn bộ hàng đợi dịch hàng loạt."}


@router.post("/api/admin/sync/novel/{novel_id}")
async def sync_single_novel_endpoint(novel_id: int):
    res = await auto_updater.sync_single_novel(novel_id)
    return res


@router.get("/api/admin/sync/logs")
async def get_sync_logs():
    return {
        "logs": auto_updater.sync_logs,
        "last_stats": auto_updater.last_sync_stats,
        "is_enabled": auto_updater.is_enabled,
        "interval_minutes": auto_updater.interval_seconds // 60
    }


@router.post("/api/admin/sync/config")
async def update_sync_config(payload: SyncConfigRequest):
    auto_updater.interval_seconds = max(300, payload.interval_minutes * 60)
    return {
        "status": "success",
        "interval_minutes": auto_updater.interval_seconds // 60,
        "message": f"Đã cập nhật chu kỳ đồng bộ tự động thành {auto_updater.interval_seconds // 60} phút/lần."
    }


@router.post("/api/novels/crawl")
async def crawl_novel_endpoint(payload: CrawlRequest, db: AsyncSession = Depends(get_db)):
    url = payload.url.strip()
    crawler = get_crawler(url)

    try:
        novel_info = await crawler.get_novel_info(url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Lỗi khi cào thông tin truyện: {str(e)}")

    catalog_url = novel_info["catalog_url"]
    identity = work_key(novel_info["title"], novel_info["author"])

    novel = await db.scalar(select(Novel).where(Novel.source_url == catalog_url))
    if novel is None and identity and not payload.allow_duplicate:
        # The same work mirrored on another Chinese platform has a different
        # catalog URL but the same fingerprint. Report it instead of importing
        # a second copy that would then be translated and paid for twice.
        twin = await db.scalar(select(Novel).where(Novel.work_key == identity).order_by(Novel.id))
        if twin is not None:
            name = twin.title_vi or twin.title
            return {
                "status": "duplicate",
                "novel_id": twin.id,
                "title": name,
                "existing_source_url": twin.source_url,
                "existing_source_name": twin.source_name,
                "total_chapters": twin.total_chapters,
                "message": (f"'{name}' đã có trong thư viện từ nguồn '{twin.source_name}'. "
                            f"Gửi lại với allow_duplicate=true nếu vẫn muốn nạp bản sao từ nguồn này."),
            }

    if novel is None:
        values = {
            "title": novel_info["title"],
            "title_vi": payload.title_vi or novel_info["title"],
            "author": novel_info["author"],
            "description": novel_info["description"],
            "cover_url": novel_info["cover_url"],
            "source_url": catalog_url,
            "source_name": novel_info["source_name"],
            "work_key": identity or None,
        }
        # Two admins pasting the same link race here; the unique index decides.
        await db.execute(dialect_insert(Novel).values(**values)
                         .on_conflict_do_nothing(index_elements=["source_url"]))
        await db.commit()
        novel = await db.scalar(select(Novel).where(Novel.source_url == catalog_url))
        if novel is None:
            raise HTTPException(status_code=500, detail="Không thể tạo bản ghi truyện.")

    try:
        chapters_data = await crawler.get_chapter_list(catalog_url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Lỗi khi cào danh sách chương: {str(e)}")

    # Same merge path as the background sync: chapters are keyed by source URL,
    # so a renumbered catalog appends instead of colliding on chapter_index.
    new_count, total, _ = await merge_catalog(novel.id, catalog_url, chapters_data)

    return {
        "status": "success",
        "novel_id": novel.id,
        "title": novel.title,
        "new_chapters": new_count,
        "total_chapters": total,
        "message": f"Đã cào '{novel.title}': thêm {new_count} chương mới, tổng {total} chương."
    }


@router.get("/api/auto-updater/status")
async def get_auto_updater_status():
    return {
        "is_enabled": auto_updater.is_enabled,
        "interval_minutes": auto_updater.interval_seconds // 60,
        "last_sync_time": auto_updater.last_sync_time.isoformat() if auto_updater.last_sync_time else None,
        "stats": auto_updater.last_sync_stats
    }


@router.post("/api/auto-updater/toggle")
async def toggle_auto_updater():
    auto_updater.is_enabled = not auto_updater.is_enabled
    return {
        "is_enabled": auto_updater.is_enabled,
        "message": f"Đã {'bật' if auto_updater.is_enabled else 'tắt'} chế độ tự động cập nhật chương mới ngầm."
    }


@router.post("/api/auto-updater/sync-now")
async def sync_now_endpoint():
    stats = await auto_updater.sync_all_novels()
    return {
        "status": "success",
        "stats": stats,
        "message": stats["last_log"]
    }


@router.post("/api/auto-updater/discover-hot")
async def discover_hot_endpoint(payload: DiscoverHotRequest):
    try:
        imported = await auto_updater.discover_hot_novels(max_novels=payload.count, category_code=payload.category)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể nạp bảng xếp hạng: {str(e)}")
    return {
        "status": "success",
        "imported_count": len(imported),
        "imported_novels": imported,
        "message": f"Đã tự động cào và nạp thành công {len(imported)} bộ truyện hot mới vào thư viện."
    }


@router.post("/api/novels/{novel_id}/translate")
async def start_translation_endpoint(novel_id: int, payload: TranslateRequest):
    result = await translation_manager.start_translation(
        novel_id=novel_id,
        start_chapter=payload.start_chapter,
        end_chapter=payload.end_chapter,
        concurrency=payload.concurrency,
        retranslate_completed=payload.retranslate_completed
    )
    return result


@router.post("/api/novels/{novel_id}/stop")
async def stop_translation_endpoint(novel_id: int):
    translation_manager.stop_translation(novel_id)
    return {"status": "stopped", "message": "Đã gửi tín hiệu dừng tiến trình dịch."}


@router.post("/api/novels/{novel_id}/translate-errors")
async def translate_errors_endpoint(novel_id: int):
    result = await translation_manager.start_translation(
        novel_id=novel_id,
        start_chapter=1,
        concurrency=3,
        retranslate_completed=False
    )
    return result


@router.post("/api/novels/{novel_id}/refresh-catalog")
async def refresh_catalog_endpoint(novel_id: int, db: AsyncSession = Depends(get_db)):
    res = await auto_updater.sync_single_novel(novel_id)
    return res


@router.get("/api/stream/{novel_id}")
async def sse_stream_endpoint(novel_id: int, request: Request):
    queue = translation_manager.subscribe(novel_id)

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            translation_manager.unsubscribe(novel_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@router.delete("/api/novels/{novel_id}")
async def delete_novel_endpoint(novel_id: int, db: AsyncSession = Depends(get_db)):
    if translation_manager.is_running(novel_id):
        translation_manager.stop_translation(novel_id)

    await db.execute(delete(Chapter).where(Chapter.novel_id == novel_id))
    await db.execute(delete(Glossary).where(Glossary.novel_id == novel_id))
    await db.execute(delete(Comment).where(Comment.novel_id == novel_id))
    await db.execute(delete(Novel).where(Novel.id == novel_id))
    await db.commit()
    return {"status": "deleted", "message": "Đã xóa toàn bộ dữ liệu bộ truyện."}


@router.post("/api/novels/{novel_id}/glossary")
async def add_glossary_endpoint(novel_id: int, payload: GlossaryCreate, db: AsyncSession = Depends(get_db)):
    g = Glossary(
        novel_id=novel_id,
        original_term=payload.original_term.strip(),
        translated_term=payload.translated_term.strip(),
        note=payload.note
    )
    db.add(g)
    await db.commit()
    await db.refresh(g)
    return {"status": "success", "id": g.id}


@router.delete("/api/glossary/{glossary_id}")
async def delete_glossary_endpoint(glossary_id: int, db: AsyncSession = Depends(get_db)):
    await db.execute(delete(Glossary).where(Glossary.id == glossary_id))
    await db.commit()
    return {"status": "deleted"}


# --- Proposals from the radar -------------------------------------------------
# A proposal is a suggestion waiting for a person. Nothing below translates: approving
# marks it, importing only reads the novel's catalog (the same call as "Thêm Link Cào"),
# and translation remains the separate manual action on the novel's own page.

@router.get("/admin/proposals", response_class=HTMLResponse)
async def admin_proposals_view(request: Request):
    return templates.TemplateResponse(request=request, name="admin/admin_proposals.html", context={})


@router.get("/api/admin/proposals")
async def list_proposals_endpoint(status: Optional[str] = Query(default=None, max_length=20),
                                  db: AsyncSession = Depends(get_db)):
    if status is not None and status not in proposals.STATUSES:
        raise HTTPException(status_code=400, detail="Trạng thái không hợp lệ.")
    rows = await proposals.list_proposals(db, status)
    return {"counts": await proposals.proposal_counts(db), "items": [proposals.proposal_dict(p) for p in rows]}


@router.post("/api/admin/proposals/import")
async def import_proposals_endpoint(payload: ProposalImportRequest, db: AsyncSession = Depends(get_db)):
    return await proposals.add_proposals(db, payload.rows)


async def _review(db: AsyncSession, proposal_id: int, status: str, note: str | None):
    try:
        item = await proposals.set_status(db, proposal_id, status, note)
    except LookupError:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất.")
    return proposals.proposal_dict(item)


@router.post("/api/admin/proposals/{proposal_id}/approve")
async def approve_proposal_endpoint(proposal_id: int, payload: ProposalReviewRequest | None = None,
                                    db: AsyncSession = Depends(get_db)):
    return await _review(db, proposal_id, "approved", payload.note if payload else None)


@router.post("/api/admin/proposals/{proposal_id}/reject")
async def reject_proposal_endpoint(proposal_id: int, payload: ProposalReviewRequest | None = None,
                                   db: AsyncSession = Depends(get_db)):
    return await _review(db, proposal_id, "rejected", payload.note if payload else None)


@router.post("/api/admin/proposals/{proposal_id}/import")
async def import_proposal_catalog_endpoint(proposal_id: int, db: AsyncSession = Depends(get_db)):
    """Approved proposal -> library: fetch the novel info and chapter list, never the translation."""
    item = await db.get(proposals.NovelProposal, proposal_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất.")
    if item.status != "approved":
        raise HTTPException(status_code=409, detail="Chỉ nạp được đề xuất đã duyệt.")
    result = await crawl_novel_endpoint(CrawlRequest(url=item.source_url, title_vi=item.title_vi), db)
    item = await db.get(proposals.NovelProposal, proposal_id)
    item.novel_id = result.get("novel_id")
    item.status = "imported" if result["status"] == "success" else "duplicate"
    item.reviewed_at = utcnow()
    await db.commit()
    return {**result, "proposal": proposals.proposal_dict(item)}


# --- Comment moderation -------------------------------------------------------
# Hiding keeps the row (an admin can restore it); deleting removes it for good.

COMMENT_PAGE_SIZE = 30


@router.get("/admin/comments", response_class=HTMLResponse)
async def admin_comments_view(request: Request):
    return templates.TemplateResponse(request=request, name="admin/admin_comments.html", context={})


@router.get("/api/admin/comments")
async def list_comments_admin(state: str = Query(default="visible", pattern="^(visible|hidden|all|reported)$"),
                              page: int = Query(default=1, ge=1, le=10_000),
                              db: AsyncSession = Depends(get_db)):
    reports = (select(CommentReport.comment_id, func.count().label("total")).group_by(CommentReport.comment_id).subquery())
    query = (select(Comment, Novel.title_vi, Novel.title, func.coalesce(reports.c.total, 0))
             .join(Novel, Novel.id == Comment.novel_id).outerjoin(reports, reports.c.comment_id == Comment.id))
    if state == "reported":
        query = query.where(reports.c.total > 0, Comment.hidden.is_(False))
    elif state != "all":
        query = query.where(Comment.hidden.is_(state == "hidden"))
    query = query.order_by(desc(Comment.created_at), desc(Comment.id)).limit(COMMENT_PAGE_SIZE).offset((page - 1) * COMMENT_PAGE_SIZE)
    rows = (await db.execute(query)).all()
    return {"page": page, "items": [{
        "id": c.id, "novel_id": c.novel_id, "novel_title": title_vi or title, "chapter_index": c.chapter_index,
        "user_name": c.user_name, "content": c.content, "hidden": bool(c.hidden), "likes": c.likes or 0,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "actor": (c.actor_key or "")[:8], "reports": int(reported),
        "parent_id": c.parent_id, "guest": c.user_id is None,
    } for c, title_vi, title, reported in rows]}


async def _comment_or_404(db: AsyncSession, comment_id: int) -> Comment:
    comment = await db.get(Comment, comment_id)
    if comment is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy bình luận.")
    return comment


@router.post("/api/admin/comments/{comment_id}/hide")
async def hide_comment_endpoint(comment_id: int, db: AsyncSession = Depends(get_db)):
    (await _comment_or_404(db, comment_id)).hidden = True
    await db.commit()
    return {"status": "hidden", "id": comment_id}


@router.post("/api/admin/comments/{comment_id}/unhide")
async def unhide_comment_endpoint(comment_id: int, db: AsyncSession = Depends(get_db)):
    (await _comment_or_404(db, comment_id)).hidden = False
    await db.commit()
    return {"status": "visible", "id": comment_id}


@router.delete("/api/admin/comments/{comment_id}")
async def delete_comment_endpoint(comment_id: int, db: AsyncSession = Depends(get_db)):
    await db.delete(await _comment_or_404(db, comment_id))
    await db.commit()
    return {"status": "deleted", "id": comment_id}


# --- Chinese source data health -------------------------------------------------
# Read-only report (same numbers as scripts/check_raw_data.py) plus the one write an admin
# needs by hand: correcting a chapter's kind. A manual kind survives every later sync and
# cleanup; "Trả về tự động" hands it back to the classifier.

DATA_REVIEW_PAGE = 50


@router.get("/admin/data-check", response_class=HTMLResponse)
async def admin_data_check_view(request: Request):
    return templates.TemplateResponse(request=request, name="admin/admin_data_check.html", context={})


@router.get("/api/admin/data-check")
async def data_check_endpoint(stale_days: int = Query(default=7, ge=1, le=365), db: AsyncSession = Depends(get_db)):
    return await data_check.quick_report(db, stale_days=stale_days)


@router.get("/api/admin/data-check/chapters")
async def data_check_chapters(filter: str = Query(default="notice", pattern="^(notice|image|refetch|manual)$"),
                              novel_id: Optional[int] = Query(default=None, ge=1),
                              page: int = Query(default=1, ge=1, le=10_000),
                              db: AsyncSession = Depends(get_db)):
    query = (select(Chapter.id, Chapter.novel_id, Chapter.chapter_index, Chapter.chapter_title_raw,
                    Chapter.kind, Chapter.kind_manual, Chapter.needs_refetch,
                    func.length(Chapter.content_raw).label("length"),
                    func.substr(Chapter.content_raw, 1, 160).label("preview"), Novel.title_vi, Novel.title)
             .join(Novel, Novel.id == Chapter.novel_id))
    if filter == "refetch":
        query = query.where(Chapter.needs_refetch.is_(True))
    elif filter == "manual":
        query = query.where(Chapter.kind_manual.is_(True))
    else:
        query = query.where(Chapter.kind == filter)
    if novel_id:
        query = query.where(Chapter.novel_id == novel_id)
    rows = (await db.execute(query.order_by(Chapter.novel_id, Chapter.chapter_index)
                             .limit(DATA_REVIEW_PAGE).offset((page - 1) * DATA_REVIEW_PAGE))).all()
    return {"page": page, "page_size": DATA_REVIEW_PAGE, "labels": KIND_LABELS, "items": [{
        "id": row.id, "novel_id": row.novel_id, "novel_title": row.title_vi or row.title,
        "chapter_index": row.chapter_index, "title": row.chapter_title_raw, "kind": row.kind or "story",
        "manual": bool(row.kind_manual), "needs_refetch": bool(row.needs_refetch),
        "length": row.length or 0, "preview": clean_content(row.preview or "").text[:120],
    } for row in rows]}


@router.post("/api/admin/chapters/{chapter_id}/kind")
async def set_chapter_kind(chapter_id: int, payload: ChapterKindRequest, db: AsyncSession = Depends(get_db)):
    chapter = await db.get(Chapter, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
    if payload.manual:
        chapter.kind, chapter.kind_manual = payload.kind, True
    else:
        chapter.kind_manual = False
        chapter.kind = classify_chapter(chapter.chapter_title_raw, chapter.content_raw or "")
    await db.commit()
    return {"id": chapter.id, "kind": chapter.kind, "manual": bool(chapter.kind_manual)}
