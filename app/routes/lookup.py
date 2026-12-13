"""API công khai: dán link video YouTube/TikTok để tìm truyện (docs/TIM-TRUYEN-QUA-VIDEO.md, mục 7).

Không gọi mạng ra ngoài. Thao tác duyệt nằm ở app/routes/admin.py.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import keyed_hash
from app.database import get_db
from app.lookup import api
from app.lookup.models import PLATFORMS
from app.lookup.video_url import BadVideoURL, VideoRef, parse_video_url

router = APIRouter()

LOOKUP_LIMIT = (20, 3600)
CHOOSE_LIMIT = (5, 3600)
REPORT_LIMIT = (10, 3600)
STATUS_LIMIT = (60, 600)


class LookupBody(BaseModel):
    url: str = Field(max_length=2000)


class ChooseBody(BaseModel):
    work_id: Optional[int] = None


def _limit(request: Request, name: str, rule):
    limit, seconds = rule
    if not request.app.state.rate_limiter.allow(f"lookup-{name}:{request.state.actor_key}", limit, seconds):
        raise HTTPException(429, "Bạn tra hơi nhiều, đợi chút rồi thử lại nhé.", headers={"Retry-After": str(seconds)})


def _ref(platform: str, video_id: str) -> VideoRef:
    """Dựng lại tham chiếu từ đường dẫn API; chỉ nhận đúng dạng parse_video_url tạo ra."""
    if platform not in PLATFORMS:
        raise HTTPException(404, "Không có video này.")
    if platform == "youtube":
        url = f"https://www.youtube.com/watch?v={video_id}"
    elif video_id.startswith("s:"):
        url = f"https://vt.tiktok.com/{video_id[2:]}/"
    else:
        url = f"https://www.tiktok.com/@/video/{video_id}"
    try:
        ref = parse_video_url(url)
    except BadVideoURL:
        raise HTTPException(404, "Không có video này.")
    if ref.video_id != video_id:
        raise HTTPException(404, "Không có video này.")
    return ref


@router.post("/api/lookup")
async def lookup_video(body: LookupBody, request: Request, db: AsyncSession = Depends(get_db)):
    try:
        ref = parse_video_url(body.url)
    except BadVideoURL as error:
        raise HTTPException(400, str(error))
    _limit(request, "find", LOOKUP_LIMIT)
    result = await api.lookup(db, ref, enqueue=True)
    return _with_ref(result, ref)


@router.get("/api/lookup/{platform}/{video_id}")
async def lookup_status(platform: str, video_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    ref = _ref(platform, video_id)
    _limit(request, "status", STATUS_LIMIT)
    result = await api.lookup(db, ref, enqueue=False)
    if result is None:
        raise HTTPException(404, "Chưa ai tra video này.")
    return _with_ref(result, ref)


@router.post("/api/lookup/{platform}/{video_id}/choose")
async def lookup_choose(platform: str, video_id: str, body: ChooseBody, request: Request,
                        db: AsyncSession = Depends(get_db)):
    ref = _ref(platform, video_id)
    _limit(request, "choose", CHOOSE_LIMIT)
    reader = getattr(request.state, "current_user", None)
    voter = keyed_hash(f"lookup-vote:{reader.id}" if reader is not None else f"lookup-vote:{request.state.actor_key}")
    try:
        result = await api.choose(db, ref, body.work_id, voter_hash=voter,
                                  user_id=reader.id if reader is not None else None)
    except api.ChoiceError as error:
        raise HTTPException(409, str(error))
    return result


@router.post("/api/lookup/{platform}/{video_id}/notify")
async def lookup_notify(platform: str, video_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    ref = _ref(platform, video_id)
    reader = getattr(request.state, "current_user", None)
    if reader is None:
        raise HTTPException(401, "Bạn đăng nhập để được báo khi tìm ra nhé.")
    _limit(request, "notify", CHOOSE_LIMIT)
    if not await api.ask_notify(db, ref, reader.id):
        raise HTTPException(409, "Video này không còn chờ tìm.")
    return {"status": "success"}


@router.post("/api/lookup-links/{link_id}/report")
async def lookup_report_link(link_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    _limit(request, "report", REPORT_LIMIT)
    if not request.app.state.rate_limiter.allow(f"lookup-report-once:{request.state.actor_key}:{link_id}", 1, 86400):
        return {"status": "success", "new": False}
    if not await api.report_link(db, link_id):
        raise HTTPException(404, "Không có link này.")
    return {"status": "success", "new": True}


def _with_ref(result: dict, ref: VideoRef) -> dict:
    result = dict(result)
    result["platform"], result["video_id"], result["video_url"] = ref.platform, ref.video_id, ref.url
    return result
