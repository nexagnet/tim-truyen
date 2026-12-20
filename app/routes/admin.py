import asyncio
import datetime
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import HTMLResponse, StreamingResponse, FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, func, desc
from sqlalchemy.orm import load_only

from app import config
from app.auth import require_admin, keyed_hash, utcnow
from app.database import get_db, AsyncSessionLocal, dialect_insert
from app.models import Novel, Chapter, Glossary, SystemSetting, Comment, CommentReport, Interaction, NovelRights, RightsClaim, TakedownBatch
from app import catalog, edge_purge
from app import ai_stories, links, proposals, rights, translation_settings
from app.lookup import admin_ops as lookup_admin
from app.schemas import (RightsUpdate, VisibilityUpdate, RightsBulkStatus, TakedownRequest, TakedownConfirm,
                         RightsPolicyUpdate, RightsClaimResolve)
from app.schemas import AiStoryImportRequest, LookupDecision, LookupLinkStatus, LookupSiteUpdate
from app.schemas import (ChapterKindRequest, ProposalImportRequest, ProposalReviewRequest, CrawlRequest, TranslateRequest, BatchTranslateRequest, SyncConfigRequest, TranslationLimitsRequest, GlossaryCreate, DiscoverHotRequest, CommentCreate)
from app.crawler import get_crawler
from app.crawler.auto_updater import auto_updater
from app.crawler.identity import work_key
from app.crawler.cleaner import KIND_LABELS, classify_chapter, clean_content
from app.crawler.sync_store import merge_catalog
from app import data_check
from app.translator import translation_manager
from app.translator.batch_manager import batch_manager
from app.translator.job_models import DailyTokenBudget, TranslationTask, TranslationUsage
from app.exporters import export_to_txt, export_to_epub
from app.web import templates

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(require_admin)])


# Rough size of one translated chapter, used only for the cost estimates shown
# before a run starts. The dispatcher reserves the real amount per call.
EST_TOKENS_PER_CHAPTER = 8000


# Times are stored in UTC; the admin reads them in Vietnam time (UTC+7, no DST).
VN_TZ = datetime.timezone(datetime.timedelta(hours=7))


def _local_time(value) -> str:
    """UTC datetime (naive or aware) or a sync-log 'HH:MM:SS dd/mm/YYYY' string -> 'HH:MM dd/mm' in VN time."""
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.datetime.strptime(value, "%H:%M:%S %d/%m/%Y")
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(VN_TZ).strftime("%H:%M %d/%m")


def _budget_context(tokens_today: int, limit: int) -> dict:
    """Daily token budget and prices, shared by every page that shows an estimate."""
    return {
        "tokens_today": tokens_today,
        "token_limit": limit,
        "tokens_left": max(0, limit - tokens_today),
        "est_tokens_per_chapter": EST_TOKENS_PER_CHAPTER,
        "price_in": config.DEEPSEEK_INPUT_USD_PER_MILLION,
        "price_out": config.DEEPSEEK_OUTPUT_USD_PER_MILLION,
        "max_concurrency": config.MAX_CONCURRENT_TRANSLATIONS,
    }


async def _admin_shell(db: AsyncSession) -> dict:
    """What the sidebar and header show on every admin page."""
    today = utcnow().date().isoformat()
    tokens_today = await db.scalar(select(DailyTokenBudget.reserved_tokens).where(DailyTokenBudget.day == today)) or 0
    counts = await proposals.proposal_counts(db)
    limit = await translation_settings.daily_token_limit(db)
    try:
        # The web process does not run the sync loop: read what the worker reads.
        await auto_updater.load_settings()
    except ValueError:
        logger.warning("Stored auto-updater settings are invalid; showing the defaults.")
    return {
        "links": await links.link_status(db),
        "pending_proposals": counts.get("proposed", 0),
        "proposal_counts": counts,
        "auto_translate_on_sync": auto_updater.auto_translate_on_sync,
        **_budget_context(tokens_today, limit),
    }


async def _novel_usage(db: AsyncSession, novel_ids=None) -> dict:
    """Tokens and estimated dollars spent per novel, from the usage ledger."""
    query = (select(Chapter.novel_id,
                    func.coalesce(func.sum(TranslationUsage.prompt_tokens + TranslationUsage.completion_tokens), 0),
                    func.coalesce(func.sum(TranslationUsage.estimated_usd), 0.0))
             .join(Chapter, Chapter.id == TranslationUsage.chapter_id)
             .group_by(Chapter.novel_id))
    if novel_ids is not None:
        query = query.where(Chapter.novel_id.in_(novel_ids))
    return {novel_id: {"tokens": int(tokens or 0), "usd": float(usd or 0)}
            for novel_id, tokens, usd in (await db.execute(query)).all()}


async def _running_novel_ids(db: AsyncSession) -> set:
    """Novels with an active translation task (same test as translation_manager.is_running)."""
    rows = await db.execute(select(TranslationTask.novel_id).where(TranslationTask.active_key.is_not(None)).distinct())
    return {novel_id for (novel_id,) in rows.all()}


async def _all_novels(db: AsyncSession):
    result = await db.execute(select(Novel).options(load_only(
        Novel.id, Novel.title, Novel.title_vi, Novel.author, Novel.cover_url, Novel.source_name,
        Novel.total_chapters, Novel.translated_chapters, Novel.request_count, Novel.updated_at, Novel.created_at,
    )).order_by(desc(Novel.request_count), desc(Novel.updated_at)))
    return result.scalars().all()


@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard_view(request: Request, db: AsyncSession = Depends(get_db)):
    novels = await _all_novels(db)
    shell = await _admin_shell(db)
    error_chapters = await db.scalar(select(func.count()).select_from(Chapter).where(Chapter.status == "error")) or 0
    # Sum in Python: a Jinja {% set %} inside a loop is not visible after it, which
    # kept this total at 0 on the old dashboard.
    total_requests = sum(n.request_count or 0 for n in novels)
    requested = [n for n in novels if (n.request_count or 0) > 0]
    waiting = [n for n in requested if (n.translated_chapters or 0) < (n.total_chapters or 0)]
    batch_status = await batch_manager.get_status()

    return templates.TemplateResponse(
        request=request,
        name="admin/admin_dashboard.html",
        context={
            **shell,
            "novels": novels,
            "novel_count": len(novels),
            "total_chapters_all": sum(n.total_chapters or 0 for n in novels),
            "total_translated_all": sum(n.translated_chapters or 0 for n in novels),
            "total_requests": total_requests,
            "top_requested": requested[:5],
            "requested_waiting": len(waiting),
            "error_chapters": error_chapters,
            "auto_updater_enabled": auto_updater.is_enabled,
            "auto_updater_interval": auto_updater.interval_seconds // 60,
            "last_sync_time": _local_time(auto_updater.last_sync_time),
            "batch_status": batch_status,
            "running_ids": await _running_novel_ids(db),
        }
    )


@router.get("/admin/library", response_class=HTMLResponse)
async def admin_library_view(request: Request, db: AsyncSession = Depends(get_db)):
    novels = await _all_novels(db)
    running = await _running_novel_ids(db)
    return templates.TemplateResponse(
        request=request,
        name="admin/admin_library.html",
        context={**await _admin_shell(db), "novels": novels, "running_ids": running},
    )


@router.get("/admin/batch", response_class=HTMLResponse)
async def admin_batch_view(request: Request, db: AsyncSession = Depends(get_db)):
    novels = await _all_novels(db)
    selected = set()
    for part in request.query_params.get("ids", "").split(","):
        if part.strip().isdigit():
            selected.add(int(part))
    return templates.TemplateResponse(
        request=request,
        name="admin/admin_batch.html",
        context={**await _admin_shell(db), "novels": novels, "selected_ids": selected},
    )


@router.get("/admin/sync", response_class=HTMLResponse)
async def admin_sync_view(request: Request, db: AsyncSession = Depends(get_db)):
    shell = await _admin_shell(db)
    interval = auto_updater.interval_seconds // 60
    next_sync = None
    if auto_updater.is_enabled and auto_updater.last_sync_time:
        next_sync = auto_updater.last_sync_time + datetime.timedelta(seconds=auto_updater.interval_seconds)
    return templates.TemplateResponse(
        request=request,
        name="admin/admin_sync.html",
        context={
            **shell,
            "auto_updater_enabled": auto_updater.is_enabled,
            "auto_updater_interval": interval,
            "last_sync_time": _local_time(auto_updater.last_sync_time),
            "next_sync_time": _local_time(next_sync),
            "last_sync_stats": auto_updater.last_sync_stats,
            "sync_logs": [{**log, "local_time": _local_time(log.get("time"))}
                          for log in reversed(auto_updater.sync_logs[-50:])],
            "allowed_hosts": config.CRAWLER_ALLOWED_HOSTS,
        },
    )


@router.get("/admin/novel/{novel_id}", response_class=HTMLResponse)
async def admin_novel_translate_view(novel_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    novel_res = await db.execute(select(Novel).where(Novel.id == novel_id))
    novel = novel_res.scalar_one_or_none()
    if not novel:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")

    # The chapter table needs titles and states, not the chapter text itself.
    chapters_res = await db.execute(
        select(Chapter).options(load_only(
            Chapter.id, Chapter.novel_id, Chapter.chapter_index, Chapter.chapter_title_raw,
            Chapter.chapter_title_vi, Chapter.status, Chapter.error_msg, Chapter.translated_at,
        )).where(Chapter.novel_id == novel_id).order_by(Chapter.chapter_index)
    )
    chapters = chapters_res.scalars().all()
    chapter_tokens = {chapter_id: int(tokens or 0) for chapter_id, tokens in (await db.execute(
        select(TranslationUsage.chapter_id,
               func.sum(TranslationUsage.prompt_tokens + TranslationUsage.completion_tokens))
        .join(Chapter, Chapter.id == TranslationUsage.chapter_id)
        .where(Chapter.novel_id == novel_id)
        .group_by(TranslationUsage.chapter_id))).all()}
    usage = (await _novel_usage(db, [novel_id])).get(novel_id, {"tokens": 0, "usd": 0.0})
    chapter_counts = {"done": 0, "error": 0, "pending": 0}
    for chapter in chapters:
        key = ("done" if chapter.status == "completed"
               else "error" if chapter.status in ("error", "needs_review") else "pending")
        chapter_counts[key] += 1

    glossaries_res = await db.execute(
        select(Glossary).where((Glossary.novel_id == novel_id) | (Glossary.novel_id.is_(None)))
    )
    glossaries = glossaries_res.scalars().all()

    return templates.TemplateResponse(
        request=request,
        name="admin/admin_novel_translate.html",
        context={
            **await _admin_shell(db),
            "novel": novel,
            "chapters": chapters,
            "glossaries": glossaries,
            "chapter_tokens": chapter_tokens,
            "usage": usage,
            "chapter_counts": chapter_counts,
            "is_running": novel_id in await _running_novel_ids(db),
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


@router.post("/api/admin/translation/limits")
async def update_translation_limits(payload: TranslationLimitsRequest, db: AsyncSession = Depends(get_db)):
    limit = await translation_settings.save_daily_token_limit(db, payload.daily_token_limit)
    return {"status": "success", "daily_token_limit": limit,
            "message": f"Đã lưu hạn mức {limit:,} token mỗi ngày.".replace(",", ".")}


@router.post("/api/admin/sync/config")
async def update_sync_config(payload: SyncConfigRequest):
    # Saved in the database: the worker on the home PC reads it from there. The request's
    # auto_translate field is ignored on purpose, translation only starts from a click.
    await auto_updater.configure(interval_seconds=max(300, payload.interval_minutes * 60))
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
            # Strict copyright mode keeps a new import hidden until its rights are recorded.
            "visibility": await rights.initial_visibility(db),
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
    await auto_updater.load_settings()
    await auto_updater.configure(enabled=not auto_updater.is_enabled)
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
    # Only the chapters that failed: without errors_only this queued every
    # untranslated chapter of the novel, which costs far more than the button says.
    result = await translation_manager.start_translation(
        novel_id=novel_id,
        start_chapter=1,
        errors_only=True,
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
async def admin_proposals_view(request: Request, db: AsyncSession = Depends(get_db)):
    return templates.TemplateResponse(request=request, name="admin/admin_proposals.html",
                                      context=await _admin_shell(db))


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


# --- Stories written by the NIE engine ----------------------------------------
# The owner exports a story from NIE and loads the file here. Chapters NIE marks needs_review stay unpublished.

@router.post("/api/admin/ai-stories/import")
async def import_ai_story_endpoint(payload: AiStoryImportRequest, db: AsyncSession = Depends(get_db)):
    try:
        result = await ai_stories.import_story(db, payload.model_dump())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    result["cache_purged"] = await edge_purge.purge_everything() if result["added"] or result["updated"] else None
    return result


# --- Find a novel from a review video ----------------------------------------
# Review queue for app/lookup: uncertain videos, sites waiting to be enabled, links readers reported,
# and the home PC's request queue. Nothing here calls YouTube, TikTok, a reading site or DeepSeek.

@router.get("/admin/tim-qua-video", response_class=HTMLResponse)
async def admin_lookup_view(request: Request, db: AsyncSession = Depends(get_db)):
    return templates.TemplateResponse(request=request, name="admin/admin_lookup.html", context=await _admin_shell(db))


@router.get("/api/admin/lookup/overview")
async def lookup_overview_endpoint(db: AsyncSession = Depends(get_db)):
    return await lookup_admin.overview(db)


@router.get("/api/admin/lookup/videos")
async def lookup_videos_endpoint(status: str = Query(default="candidates", max_length=20),
                                 offset: int = Query(default=0, ge=0, le=100000), db: AsyncSession = Depends(get_db)):
    if status not in lookup_admin.VIDEO_TABS:
        raise HTTPException(status_code=400, detail="Trạng thái không hợp lệ.")
    return {"items": await lookup_admin.list_videos(db, status, offset)}


@router.post("/api/admin/lookup/videos/{solution_id}/decide")
async def lookup_decide_endpoint(solution_id: int, payload: LookupDecision, db: AsyncSession = Depends(get_db)):
    try:
        return await lookup_admin.decide_video(db, solution_id, status=payload.status, work_id=payload.work_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Không tìm thấy video.")
    except lookup_admin.AdminError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.get("/api/admin/lookup/works")
async def lookup_works_endpoint(q: str = Query(default="", max_length=100), db: AsyncSession = Depends(get_db)):
    return {"items": await lookup_admin.search_works(db, q)}


@router.get("/api/admin/lookup/sites")
async def lookup_sites_endpoint(db: AsyncSession = Depends(get_db)):
    return {"items": await lookup_admin.list_sites(db)}


@router.post("/api/admin/lookup/sites/{site_id}")
async def lookup_site_update_endpoint(site_id: int, payload: LookupSiteUpdate, db: AsyncSession = Depends(get_db)):
    try:
        return await lookup_admin.update_site(db, site_id, **payload.model_dump())
    except LookupError:
        raise HTTPException(status_code=404, detail="Không tìm thấy trang.")
    except lookup_admin.AdminError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.get("/api/admin/lookup/links")
async def lookup_links_endpoint(reported: bool = True, offset: int = Query(default=0, ge=0, le=100000),
                                db: AsyncSession = Depends(get_db)):
    return {"items": await lookup_admin.list_links(db, reported_only=reported, offset=offset)}


@router.post("/api/admin/lookup/links/{link_id}/status")
async def lookup_link_status_endpoint(link_id: int, payload: LookupLinkStatus, db: AsyncSession = Depends(get_db)):
    try:
        return await lookup_admin.set_link_status(db, link_id, payload.status)
    except LookupError:
        raise HTTPException(status_code=404, detail="Không tìm thấy link.")


@router.get("/api/admin/lookup/requests")
async def lookup_requests_endpoint(db: AsyncSession = Depends(get_db)):
    return {"items": await lookup_admin.list_requests(db)}


@router.post("/api/admin/lookup/requests/{request_id}/retry")
async def lookup_retry_endpoint(request_id: int, db: AsyncSession = Depends(get_db)):
    try:
        return await lookup_admin.retry_request(db, request_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Không tìm thấy yêu cầu.")


# --- Comment moderation -------------------------------------------------------
# Hiding keeps the row (an admin can restore it); deleting removes it for good.

COMMENT_PAGE_SIZE = 30


@router.get("/admin/comments", response_class=HTMLResponse)
async def admin_comments_view(request: Request, db: AsyncSession = Depends(get_db)):
    return templates.TemplateResponse(request=request, name="admin/admin_comments.html",
                                      context=await _admin_shell(db))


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



# --- Copyright management (see app/rights.py and docs/RIGHTS.md) ---

RIGHTS_PAGE_SIZE = 50
TAKEDOWN_WORD = "GỠ"


def _actor(request: Request) -> str:
    session = getattr(request.state, "admin_session", None)
    return (getattr(session, "username", None) or "admin")[:100]


async def _novel_or_404(db: AsyncSession, novel_id: int) -> Novel:
    novel = await db.get(Novel, novel_id)
    if novel is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy truyện.")
    return novel


@router.get("/admin/ban-quyen", response_class=HTMLResponse)
async def admin_rights_view(request: Request):
    return templates.TemplateResponse(request=request, name="admin/admin_rights.html", context={
        "statuses": rights.STATUSES, "visibilities": rights.VISIBILITIES, "scopes": rights.SCOPES,
        "not_enough": rights.NOT_ENOUGH, "takedown_word": TAKEDOWN_WORD})


@router.get("/api/admin/rights/overview")
async def rights_overview_endpoint(db: AsyncSession = Depends(get_db)):
    if await rights.apply_expiries(db):
        await edge_purge.purge_everything()
    return await rights.overview(db)


@router.get("/api/admin/rights/novels")
async def rights_list_endpoint(status: Optional[str] = Query(default=None, max_length=20),
                               visibility: Optional[str] = Query(default=None, pattern="^(public|info|hidden)$"),
                               q: Optional[str] = Query(default=None, max_length=100),
                               page: int = Query(default=1, ge=1, le=10_000),
                               db: AsyncSession = Depends(get_db)):
    query = select(Novel, NovelRights).outerjoin(NovelRights, NovelRights.novel_id == Novel.id)
    count = select(func.count(Novel.id))
    filters = []
    if status == "not_enough":
        filters.append(Novel.rights_status.in_(rights.NOT_ENOUGH))
    elif status:
        if status not in rights.STATUS_LABELS:
            raise HTTPException(status_code=422, detail="Tình trạng không hợp lệ.")
        filters.append(Novel.rights_status == status)
    if visibility:
        filters.append(Novel.visibility == visibility)
    if q and q.strip():
        filters.append(catalog.search_filter(q.strip()))
    for clause in filters:
        query, count = query.where(clause), count.where(clause)
    total = int(await db.scalar(count) or 0)
    rows = (await db.execute(query.order_by(desc(Novel.view_count), Novel.id)
                             .limit(RIGHTS_PAGE_SIZE).offset((page - 1) * RIGHTS_PAGE_SIZE))).all()
    return {"page": page, "page_size": RIGHTS_PAGE_SIZE, "total": total,
            "items": [rights.rights_dict(novel, record) for novel, record in rows]}


@router.get("/api/admin/rights/novels/{novel_id}")
async def rights_detail_endpoint(novel_id: int, db: AsyncSession = Depends(get_db)):
    novel = await _novel_or_404(db, novel_id)
    record = await db.get(NovelRights, novel_id)
    data = rights.rights_dict(novel, record)
    data["history"] = [rights.event_dict(item) for item in await rights.history(db, novel_id, 50)]
    return data


@router.put("/api/admin/rights/novels/{novel_id}")
async def rights_update_endpoint(novel_id: int, payload: RightsUpdate, request: Request,
                                 db: AsyncSession = Depends(get_db)):
    novel = await _novel_or_404(db, novel_id)
    try:
        record = await rights.update_rights(db, novel, payload.model_dump(), _actor(request))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    await db.commit()
    await db.refresh(novel)
    return rights.rights_dict(novel, record)


@router.post("/api/admin/rights/novels/{novel_id}/visibility")
async def rights_visibility_endpoint(novel_id: int, payload: VisibilityUpdate, request: Request,
                                     db: AsyncSession = Depends(get_db)):
    novel = await _novel_or_404(db, novel_id)
    record = await db.get(NovelRights, novel_id)
    if payload.visibility == "public" and not payload.override and not rights.allows_full_text(
            novel.rights_status, record.scope if record else "full_text", record.expires_on if record else None):
        raise HTTPException(status_code=409, detail="Truyện này chưa đủ quyền để hiện toàn văn. "
                                                    "Ghi nhận bản quyền trước, hoặc xác nhận hiện dù chưa đủ quyền.")
    changed = await rights.set_visibility(db, novel, payload.visibility, _actor(request),
                                          reason=payload.reason or ("Hiện dù chưa đủ quyền" if payload.override else None))
    await db.commit()
    purged = await edge_purge.purge_everything() if changed else None
    return {"id": novel_id, "visibility": novel.visibility, "changed": changed, "cache_purged": purged}


@router.post("/api/admin/rights/bulk-status")
async def rights_bulk_status_endpoint(payload: RightsBulkStatus, request: Request, db: AsyncSession = Depends(get_db)):
    changed = await rights.set_status_many(db, payload.novel_ids, payload.status, _actor(request))
    return {"changed": changed, "status": payload.status}


@router.post("/api/admin/rights/takedown/preview")
async def takedown_preview_endpoint(payload: TakedownRequest, db: AsyncSession = Depends(get_db)):
    if await rights.apply_expiries(db):
        await edge_purge.purge_everything()
    try:
        return await rights.preview_takedown(db, payload.statuses, payload.mode)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.post("/api/admin/rights/takedown")
async def takedown_endpoint(payload: TakedownConfirm, request: Request, db: AsyncSession = Depends(get_db)):
    if payload.confirm_word.strip().upper() != TAKEDOWN_WORD:
        raise HTTPException(status_code=422, detail=f"Gõ chữ {TAKEDOWN_WORD} để xác nhận.")
    try:
        result = await rights.execute_takedown(db, statuses=payload.statuses, mode=payload.mode, token=payload.token,
                                               actor=_actor(request), note=payload.note)
    except rights.StalePreview as error:
        raise HTTPException(status_code=409, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    result.pop("novel_ids", None)
    result["cache_purged"] = await edge_purge.purge_everything() if result["novel_count"] else None
    return result


@router.get("/api/admin/rights/batches")
async def takedown_batches_endpoint(db: AsyncSession = Depends(get_db)):
    batches = (await db.scalars(select(TakedownBatch).order_by(desc(TakedownBatch.id)).limit(50))).all()
    return {"items": [rights.batch_dict(batch) for batch in batches]}


@router.post("/api/admin/rights/batches/{batch_id}/restore")
async def takedown_restore_endpoint(batch_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    try:
        result = await rights.restore_batch(db, batch_id, _actor(request))
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    result["cache_purged"] = await edge_purge.purge_everything() if result.get("restored") else None
    return result


@router.get("/api/admin/rights/history")
async def rights_history_endpoint(novel_id: Optional[int] = Query(default=None, ge=1),
                                  db: AsyncSession = Depends(get_db)):
    return {"items": [rights.event_dict(item) for item in await rights.history(db, novel_id, 200)]}


@router.put("/api/admin/rights/policy")
async def rights_policy_endpoint(payload: RightsPolicyUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    return await rights.save_policy(db, strict=payload.strict, actor=_actor(request))


@router.get("/api/admin/rights/claims")
async def rights_claims_endpoint(state: str = Query(default="new", pattern="^(new|accepted|rejected|all)$"),
                                 db: AsyncSession = Depends(get_db)):
    query = (select(RightsClaim, Novel.title_vi, Novel.title).outerjoin(Novel, Novel.id == RightsClaim.novel_id)
             .order_by(desc(RightsClaim.id)).limit(100))
    if state != "all":
        query = query.where(RightsClaim.status == state)
    rows = (await db.execute(query)).all()
    return {"items": [rights.claim_dict(claim, title_vi or title) for claim, title_vi, title in rows]}


@router.post("/api/admin/rights/claims/{claim_id}/resolve")
async def rights_claim_resolve_endpoint(claim_id: int, payload: RightsClaimResolve, request: Request,
                                        db: AsyncSession = Depends(get_db)):
    try:
        claim = await rights.resolve_claim(db, claim_id, payload.decision, _actor(request),
                                           mode=payload.mode, admin_note=payload.admin_note)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error))
    data = rights.claim_dict(claim)
    data["cache_purged"] = await edge_purge.purge_everything() if payload.decision == "accept" and claim.novel_id else None
    return data


@router.get("/api/admin/rights/export.csv")
async def rights_export_endpoint(db: AsyncSession = Depends(get_db)):
    """The rights register as a spreadsheet: one row per work, for the owner's records or a lawyer."""
    import csv
    import io
    rows = (await db.execute(select(Novel, NovelRights).outerjoin(NovelRights, NovelRights.novel_id == Novel.id)
                             .order_by(Novel.id))).all()
    buffer = io.StringIO()
    buffer.write("\ufeff")  # Excel opens UTF-8 with accents correctly only with a BOM
    writer = csv.writer(buffer)
    writer.writerow(["id", "ten_truyen", "ten_goc", "tac_gia", "nguon", "tinh_trang", "hien_thi", "pham_vi",
                     "ben_cap_quyen", "lien_he", "so_hop_dong", "lanh_tho", "tu_ngay", "den_ngay", "khi_het_han",
                     "link_chinh_thuc", "link_bang_chung", "ghi_chu", "cap_nhat_boi", "cap_nhat_luc"])

    def cell(value):
        text = "" if value is None else str(value)
        # A cell that starts with = + - @ runs as a formula in Excel; novel titles are untrusted.
        return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text

    for novel, record in rows:
        writer.writerow([cell(v) for v in (
            novel.id, novel.title_vi, novel.title, novel.author, novel.source_name,
            rights.STATUS_LABELS.get(novel.rights_status, novel.rights_status), novel.visibility,
            record.scope if record else None, record.grantor if record else None,
            record.grantor_contact if record else None, record.agreement_ref if record else None,
            record.territory if record else None, record.starts_on if record else None,
            record.expires_on if record else None, record.on_expiry if record else None,
            record.official_url if record else None, record.evidence_url if record else None,
            record.note if record else None, record.updated_by if record else None,
            record.updated_at if record else None)])
    stamp = rights.today().isoformat()
    return Response(buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="ban-quyen-{stamp}.csv"',
                             "Cache-Control": "no-store"})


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
