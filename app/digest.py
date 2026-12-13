"""Weekly email about new translated chapters of a reader's favourites (opt-in, verified email only).

Built to run from the operator's home PC (scripts/send_digest.py), not from the web service.
"""
import json
import logging

from sqlalchemy import func, select

from app import config, mailer
from app.auth import utcnow
from app.models import Chapter, Novel, User
from app.urls import novel_path
from app.userdata import sanitize

logger = logging.getLogger(__name__)
MAX_NOVELS_PER_MAIL = 15


async def build_digests(db, limit: int = 200) -> list[dict]:
    """One entry per opted-in reader who has news, without sending or changing anything."""
    users = (await db.scalars(select(User).where(User.digest_enabled.is_(True), User.email.isnot(None),
                                                 User.email_verified_at.isnot(None)).order_by(User.id).limit(limit))).all()
    digests = []
    for user in users:
        try:
            favorites = sanitize(json.loads(user.data_json or "{}"))["favorites"]
        except ValueError:
            continue
        # A favourite the reader removed stays in the blob as {"removed": true} so the removal syncs.
        ids = [favorite["id"] for favorite in favorites if not favorite.get("removed")]
        if not ids:
            continue
        since = user.digest_sent_at or user.created_at
        rows = (await db.execute(
            select(Novel.id, Novel.title, Novel.title_vi, func.count(Chapter.id).label("fresh"))
            .join(Chapter, Chapter.novel_id == Novel.id)
            .where(Novel.id.in_(ids), Novel.visibility == "public", Chapter.status == "completed", Chapter.translated_at > since)
            .group_by(Novel.id, Novel.title, Novel.title_vi).order_by(func.count(Chapter.id).desc()).limit(MAX_NOVELS_PER_MAIL))).all()
        if rows:
            digests.append({"user_id": user.id, "email": user.email, "items": [
                {"novel_id": row.id, "title": row.title_vi or row.title, "new_chapters": int(row.fresh),
                 "path": novel_path(row)} for row in rows]})
    return digests


def compose(digest: dict, site_url: str) -> tuple[str, str]:
    lines = ["Truyện bạn theo dõi có chương mới:", ""]
    for item in digest["items"]:
        lines.append(f"- {item['title']}: {item['new_chapters']} chương mới\n  {site_url}{item['path']}")
    lines += ["", f"Tắt email này tại {site_url}/tai-khoan"]
    return "Chương mới trong tuần - Truyện Dịch Việt", "\n".join(lines)


async def send_digests(db, digests: list[dict], site_url: str) -> int:
    """Mail each digest and move that reader's marker forward only after the provider accepted it."""
    sent = 0
    for digest in digests:
        subject, body = compose(digest, site_url)
        if await mailer.send(digest["email"], subject, body):
            user = await db.get(User, digest["user_id"])
            user.digest_sent_at = utcnow()
            await db.commit()
            sent += 1
    return sent
