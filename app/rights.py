"""Copyright management: what the site holds for each work, and what readers may see.

Two columns on ``novels`` carry the decision so every reader query can filter cheaply:

* ``rights_status`` -- what the site holds (unknown, permission, licensed, ...).
* ``visibility``    -- what readers get: ``public`` (full text), ``info`` (title, author, synopsis,
  link to the official source; no chapter text) or ``hidden`` (410 on every page and API).

The paper trail (grantor, dates, evidence link) lives in ``novel_rights``; every change is written
to ``rights_events``. A takedown only flips ``visibility`` and records a ``takedown_batches`` row, so
one press removes every work without enough rights and one press puts them back. Nothing here
deletes chapters, translations or comments.

See docs/RIGHTS.md for the operator's guide.
"""
import datetime
import hashlib
import json
import logging
import re
import time

from sqlalchemy import and_, func, or_, select, update

from app.models import Chapter, Novel, NovelRights, RightsClaim, RightsEvent, SystemSetting, TakedownBatch
from app.urls import parse_novel_ref

logger = logging.getLogger(__name__)

# (key, Vietnamese label, short explanation). Order is the order shown to the admin.
STATUSES = (
    ("unknown", "Chưa rõ", "Chưa ghi nhận gì về bản quyền. Mọi truyện cũ bắt đầu ở đây."),
    ("no_rights", "Không có quyền", "Đã xác định là không có quyền đăng."),
    ("requested", "Đã xin phép, chờ trả lời", "Đã liên hệ tác giả hoặc đơn vị giữ quyền, chưa có trả lời."),
    ("disputed", "Đang bị khiếu nại", "Có khiếu nại bản quyền chưa xử lý xong."),
    ("expired", "Giấy phép hết hạn", "Từng có quyền nhưng đã quá ngày hết hạn."),
    ("permission", "Tác giả cho phép", "Có văn bản hoặc email đồng ý của tác giả."),
    ("licensed", "Có giấy phép / hợp đồng", "Đã mua hoặc ký hợp đồng bản quyền."),
    ("partner", "Hợp tác nhóm dịch", "Nhóm dịch có quyền dịch đã đồng ý cho đăng."),
    ("public_domain", "Hết thời hạn bảo hộ", "Tác phẩm đã thuộc về công chúng."),
    ("original", "Tự sáng tác", "Truyện do hệ thống AI hoặc người của site tự viết."),
)
STATUS_LABELS = {key: label for key, label, _ in STATUSES}
# Statuses that allow the full text, as long as the scope is not info_only and the term has not ended.
GRANTING = frozenset({"permission", "licensed", "partner", "public_domain", "original"})
NOT_ENOUGH = tuple(key for key, *_ in STATUSES if key not in GRANTING)
# Statuses whose term can end (a licence with an end date). Public domain and own works never expire.
EXPIRING = frozenset({"permission", "licensed", "partner"})

VISIBILITIES = {
    "public": "Hiện đủ",
    "info": "Chỉ thông tin + link",
    "hidden": "Ẩn hẳn (410)",
}
SCOPES = {"full_text": "Toàn văn bản dịch", "info_only": "Chỉ thông tin truyện"}
TAKEDOWN_MODES = ("hidden", "info")
SETTINGS_KEY = "rights_policy"
EXPIRY_WARNING_DAYS = 30
EXPIRY_CHECK_SECONDS = 600


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def today():
    """Licence dates are calendar days in Vietnam (UTC+7), where the owner signs them."""
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=7)).date()


# --- What a reader may see ------------------------------------------------------

def listed():
    """Filter for any list a reader sees (home, genres, rankings, search, sitemap of novels)."""
    return Novel.visibility != "hidden"


def readable():
    """Filter for anything that serves chapter text (reader, export, chapter sitemap, static export)."""
    return Novel.visibility == "public"


def is_listed(novel) -> bool:
    return getattr(novel, "visibility", "public") != "hidden"


def is_readable(novel) -> bool:
    return getattr(novel, "visibility", "public") == "public"


def allows_full_text(status, scope="full_text", expires_on=None, on_day=None) -> bool:
    """True when the recorded rights are enough to publish the translation in full."""
    if status not in GRANTING or scope == "info_only":
        return False
    return expires_on is None or status not in EXPIRING or expires_on >= (on_day or today())


# --- Policy (strict mode) --------------------------------------------------------

async def load_policy(db) -> dict:
    raw = await db.scalar(select(SystemSetting.value).where(SystemSetting.key == SETTINGS_KEY))
    try:
        values = json.loads(raw) if raw else {}
    except ValueError:
        values = {}
    return {"strict": bool(values.get("strict", False))}


async def save_policy(db, *, strict: bool, actor: str) -> dict:
    current = await load_policy(db)
    row = await db.scalar(select(SystemSetting).where(SystemSetting.key == SETTINGS_KEY))
    value = json.dumps({"strict": bool(strict)})
    if row is None:
        db.add(SystemSetting(key=SETTINGS_KEY, value=value))
    else:
        row.value = value
    if current["strict"] != bool(strict):
        db.add(RightsEvent(action="policy", old_value="strict" if current["strict"] else "open",
                           new_value="strict" if strict else "open", actor=actor))
    await db.commit()
    return {"strict": bool(strict)}


async def initial_visibility(db) -> str:
    """Visibility for a novel that is being imported. In strict mode a new work stays hidden until
    an admin records rights for it; otherwise it is public, as before this module existed."""
    return "hidden" if (await load_policy(db))["strict"] else "public"


# --- History ---------------------------------------------------------------------

def event(novel, action, old, new, actor, detail=None, batch_id=None) -> RightsEvent:
    return RightsEvent(novel_id=getattr(novel, "id", None),
                       novel_title=((getattr(novel, "title_vi", None) or getattr(novel, "title", None)) or "")[:255] or None,
                       batch_id=batch_id, action=action, old_value=old, new_value=new,
                       detail=json.dumps(detail, ensure_ascii=False) if detail is not None else None, actor=actor)


async def history(db, novel_id=None, limit=100):
    query = select(RightsEvent).order_by(RightsEvent.id.desc()).limit(max(1, min(limit, 500)))
    if novel_id is not None:
        query = query.where(RightsEvent.novel_id == novel_id)
    return (await db.scalars(query)).all()


def event_dict(item: RightsEvent) -> dict:
    return {"id": item.id, "novel_id": item.novel_id, "novel_title": item.novel_title, "batch_id": item.batch_id,
            "action": item.action, "old": item.old_value, "new": item.new_value,
            "detail": json.loads(item.detail) if item.detail else None, "actor": item.actor,
            "created_at": item.created_at.isoformat() if item.created_at else None}


# --- Changing one novel -------------------------------------------------------------

def _clean(value, limit):
    value = (value or "").strip()
    return value[:limit] or None


def _https_or_none(value):
    value = _clean(value, 500)
    if value and not value.lower().startswith(("https://", "http://")):
        raise ValueError("Đường dẫn phải bắt đầu bằng https://")
    return value


async def set_visibility(db, novel, visibility, actor, *, batch_id=None, reason=None):
    """Change what readers get for one novel and record it. Returns True when it changed."""
    if visibility not in VISIBILITIES:
        raise ValueError("Chế độ hiển thị không hợp lệ.")
    old = novel.visibility or "public"
    if old == visibility:
        return False
    novel.visibility = visibility
    novel.visibility_changed_at = utcnow()
    novel.takedown_batch_id = batch_id if visibility != "public" else None
    db.add(event(novel, "visibility", old, visibility, actor, {"reason": reason} if reason else None, batch_id))
    if visibility != "public":
        await stop_work(db, [novel.id])
    return True


async def update_rights(db, novel, payload: dict, actor: str) -> NovelRights:
    """Record what the site holds for one novel (does not commit).

    Visibility is left alone (a takedown or an explicit choice changes it), with one exception: an
    info-only scope caps a public novel at an info page."""
    status = payload.get("status", novel.rights_status or "unknown")
    if status not in STATUS_LABELS:
        raise ValueError("Tình trạng bản quyền không hợp lệ.")
    scope = payload.get("scope") or "full_text"
    if scope not in SCOPES:
        raise ValueError("Phạm vi quyền không hợp lệ.")
    on_expiry = payload.get("on_expiry") or "hidden"
    if on_expiry not in ("info", "hidden"):
        raise ValueError("Chế độ khi hết hạn chỉ là 'info' hoặc 'hidden'.")
    starts_on, expires_on = payload.get("starts_on"), payload.get("expires_on")
    if starts_on and expires_on and expires_on < starts_on:
        raise ValueError("Ngày hết hạn phải sau ngày bắt đầu.")

    record = await db.get(NovelRights, novel.id)
    if record is None:
        record = NovelRights(novel_id=novel.id)
        db.add(record)
    before = {"status": novel.rights_status, "scope": record.scope, "expires_on": str(record.expires_on or "")}
    record.scope = scope
    record.grantor = _clean(payload.get("grantor"), 255)
    record.grantor_contact = _clean(payload.get("grantor_contact"), 255)
    record.agreement_ref = _clean(payload.get("agreement_ref"), 255)
    record.territory = _clean(payload.get("territory"), 100)
    record.starts_on = starts_on
    record.expires_on = expires_on
    record.on_expiry = on_expiry
    record.official_url = _https_or_none(payload.get("official_url"))
    record.evidence_url = _https_or_none(payload.get("evidence_url"))
    record.note = _clean(payload.get("note"), 4000)
    record.updated_by = actor
    record.updated_at = utcnow()
    old_status = novel.rights_status or "unknown"
    novel.rights_status = status
    after = {"status": status, "scope": scope, "expires_on": str(expires_on or "")}
    if before != after or old_status != status:
        db.add(event(novel, "status", old_status, status, actor, {"scope": scope, "expires_on": after["expires_on"] or None}))
    if scope == "info_only" and status in GRANTING and (novel.visibility or "public") == "public":
        # The holder allowed an info page only: never leave the full text up under that record.
        await set_visibility(db, novel, "info", actor, reason="Phạm vi quyền chỉ cho trang thông tin")
    return record


async def set_status_many(db, novel_ids, status, actor) -> int:
    """Bulk-set the status of several novels (e.g. mark a batch of AI-written works "original")."""
    if status not in STATUS_LABELS:
        raise ValueError("Tình trạng bản quyền không hợp lệ.")
    novels = (await db.scalars(select(Novel).where(Novel.id.in_(list(novel_ids)[:1000])))).all()
    changed = 0
    for novel in novels:
        if (novel.rights_status or "unknown") != status:
            db.add(event(novel, "status", novel.rights_status, status, actor, {"bulk": True}))
            novel.rights_status = status
            changed += 1
    await db.commit()
    return changed


# --- The one-press takedown ---------------------------------------------------------

def _target_filter(statuses, mode):
    """Novels the takedown would change: rights not enough, and not already at (or below) `mode`.

    A licence whose end date has passed counts as not enough even before the expiry check has run."""
    clauses = [Novel.rights_status.in_(statuses)] if statuses else []
    if "expired" in statuses:
        clauses.append(and_(Novel.rights_status.in_(tuple(EXPIRING)), NovelRights.expires_on.is_not(None),
                            NovelRights.expires_on < today()))
    weak = or_(*clauses) if clauses else Novel.id.is_(None)
    already = Novel.visibility == "hidden" if mode == "hidden" else Novel.visibility.in_(("info", "hidden"))
    return and_(weak, ~already)


def _target_query(statuses, mode):
    return (select(Novel.id).outerjoin(NovelRights, NovelRights.novel_id == Novel.id)
            .where(_target_filter(statuses, mode)))


def _validate(statuses, mode):
    if mode not in TAKEDOWN_MODES:
        raise ValueError("Chế độ gỡ chỉ là 'hidden' hoặc 'info'.")
    statuses = list(dict.fromkeys(statuses or NOT_ENOUGH))
    bad = [s for s in statuses if s not in NOT_ENOUGH]
    if bad:
        raise ValueError("Chỉ gỡ được truyện chưa đủ quyền; không chọn được: " + ", ".join(bad))
    return statuses


def _token(ids, mode, statuses) -> str:
    """Fingerprint of exactly what the preview showed; the confirm must match it."""
    raw = json.dumps({"ids": sorted(ids), "mode": mode, "statuses": sorted(statuses)})
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


async def preview_takedown(db, statuses=None, mode="hidden", sample=50) -> dict:
    statuses = _validate(statuses, mode)
    ids = list((await db.scalars(_target_query(statuses, mode))).all())
    chapters = translated = 0
    rows = []
    if ids:
        totals = (await db.execute(select(func.count(Chapter.id), func.count(Chapter.content_vi))
                                   .where(Chapter.novel_id.in_(ids)))).one()
        chapters, translated = int(totals[0] or 0), int(totals[1] or 0)
        rows = (await db.execute(select(Novel.id, Novel.title, Novel.title_vi, Novel.rights_status, Novel.visibility,
                                        Novel.translated_chapters, Novel.view_count)
                                 .where(Novel.id.in_(ids)).order_by(Novel.view_count.desc(), Novel.id).limit(sample))).all()
    kept = int(await db.scalar(select(func.count(Novel.id)).where(Novel.visibility != "hidden")) or 0) - (
        len(ids) if mode == "hidden" else 0)
    return {
        "mode": mode, "statuses": statuses, "novel_count": len(ids), "chapter_count": chapters,
        "translated_count": translated, "remaining_listed": max(kept, 0), "token": _token(ids, mode, statuses),
        "sample": [{"id": r.id, "title": r.title_vi or r.title, "status": r.rights_status,
                    "status_label": STATUS_LABELS.get(r.rights_status, r.rights_status), "visibility": r.visibility,
                    "translated": r.translated_chapters or 0, "views": r.view_count or 0} for r in rows],
    }


class StalePreview(Exception):
    """The library changed between the preview and the confirm."""


async def execute_takedown(db, *, statuses=None, mode="hidden", token: str, actor: str, note=None) -> dict:
    statuses = _validate(statuses, mode)
    ids = list((await db.scalars(_target_query(statuses, mode))).all())
    if not token or token != _token(ids, mode, statuses):
        raise StalePreview("Danh sách đã thay đổi từ lúc xem trước. Vui lòng xem trước lại rồi xác nhận.")
    if not ids:
        return {"batch_id": None, "novel_count": 0, "chapter_count": 0, "translated_count": 0}
    preview = await preview_takedown(db, statuses, mode, sample=0)
    batch = TakedownBatch(mode=mode, statuses=json.dumps(statuses), novel_count=len(ids),
                          chapter_count=preview["chapter_count"], translated_count=preview["translated_count"],
                          actor=actor, note=_clean(note, 255))
    db.add(batch)
    await db.flush()
    novels = (await db.scalars(select(Novel).where(Novel.id.in_(ids)))).all()
    for novel in novels:
        old = novel.visibility or "public"
        novel.visibility = mode
        novel.visibility_changed_at = utcnow()
        novel.takedown_batch_id = batch.id
        db.add(event(novel, "takedown", old, mode, actor, {"status": novel.rights_status}, batch.id))
    await stop_work(db, ids)
    await db.commit()
    logger.warning("Takedown batch %s by %s: %d novels -> %s", batch.id, actor, len(ids), mode)
    return {"batch_id": batch.id, "novel_count": len(ids), "chapter_count": batch.chapter_count,
            "translated_count": batch.translated_count, "novel_ids": ids}


async def restore_batch(db, batch_id: int, actor: str) -> dict:
    """Undo one takedown: every novel it changed and no one has changed since goes back to what it was."""
    batch = await db.get(TakedownBatch, batch_id)
    if batch is None:
        raise LookupError("Không tìm thấy đợt gỡ.")
    if batch.restored_at is not None:
        return {"batch_id": batch_id, "restored": 0, "already": True}
    previous = {row.novel_id: row.old_value for row in (await db.execute(
        select(RightsEvent.novel_id, RightsEvent.old_value).where(
            RightsEvent.batch_id == batch_id, RightsEvent.action == "takedown"))).all()}
    novels = (await db.scalars(select(Novel).where(Novel.takedown_batch_id == batch_id))).all()
    for novel in novels:
        back = previous.get(novel.id) or "public"
        db.add(event(novel, "restore", novel.visibility, back, actor, None, batch_id))
        novel.visibility = back
        novel.visibility_changed_at = utcnow()
        novel.takedown_batch_id = None
    batch.restored_at = utcnow()
    batch.restored_by = actor
    await db.commit()
    return {"batch_id": batch_id, "restored": len(novels), "skipped": batch.novel_count - len(novels)}


def batch_dict(batch: TakedownBatch) -> dict:
    return {"id": batch.id, "mode": batch.mode, "statuses": json.loads(batch.statuses or "[]"),
            "novel_count": batch.novel_count, "chapter_count": batch.chapter_count,
            "translated_count": batch.translated_count, "actor": batch.actor, "note": batch.note,
            "created_at": batch.created_at.isoformat() if batch.created_at else None,
            "restored_at": batch.restored_at.isoformat() if batch.restored_at else None,
            "restored_by": batch.restored_by}


# --- Expiry --------------------------------------------------------------------------

async def apply_expiries(db, actor="hệ thống", on_day=None) -> list[int]:
    """Licences past their end date: status -> expired, visibility -> the record's on_expiry mode."""
    on_day = on_day or today()
    rows = (await db.execute(select(Novel, NovelRights).join(NovelRights, NovelRights.novel_id == Novel.id).where(
        Novel.rights_status.in_(tuple(EXPIRING)), NovelRights.expires_on.is_not(None),
        NovelRights.expires_on < on_day))).all()
    changed = []
    for novel, record in rows:
        db.add(event(novel, "expire", novel.rights_status, "expired", actor,
                     {"expires_on": str(record.expires_on), "mode": record.on_expiry}))
        novel.rights_status = "expired"
        target = record.on_expiry if record.on_expiry in ("info", "hidden") else "hidden"
        if novel.visibility == "public" or (target == "hidden" and novel.visibility == "info"):
            novel.visibility = target
            novel.visibility_changed_at = utcnow()
            novel.takedown_batch_id = None
        changed.append(novel.id)
    if changed:
        await stop_work(db, changed)
        await db.commit()
        logger.warning("Licence expired for %d novel(s): %s", len(changed), changed[:20])
    return changed


async def expiring_soon(db, days=EXPIRY_WARNING_DAYS, on_day=None):
    on_day = on_day or today()
    return (await db.execute(select(Novel.id, Novel.title, Novel.title_vi, Novel.rights_status, NovelRights.expires_on)
                             .join(NovelRights, NovelRights.novel_id == Novel.id)
                             .where(Novel.rights_status.in_(tuple(EXPIRING)), NovelRights.expires_on.is_not(None),
                                    NovelRights.expires_on >= on_day,
                                    NovelRights.expires_on <= on_day + datetime.timedelta(days=days))
                             .order_by(NovelRights.expires_on))).all()


class ExpiryGate:
    """Runs apply_expiries at most every few minutes, piggybacked on real traffic.

    The web host has no background worker (Render), and a timer would wake the Neon database
    around the clock just to find nothing; a visitor's request already has it awake."""

    def __init__(self, every=EXPIRY_CHECK_SECONDS):
        self.every = every
        self.last = None  # not 0.0: a freshly booted machine's monotonic clock may read under `every`

    def due(self) -> bool:
        return self.last is None or time.monotonic() - self.last >= self.every

    async def run(self, session_factory):
        if not self.due():
            return
        self.last = time.monotonic()
        try:
            async with session_factory() as db:
                changed = await apply_expiries(db)
            if changed:
                from app import edge_purge
                await edge_purge.purge_everything()
        except Exception:  # never break a page over housekeeping
            logger.exception("Licence expiry check failed")


expiry_gate = ExpiryGate()


# --- Keep the workers away from removed works ------------------------------------------

async def stop_work(db, novel_ids):
    """Cancel queued translation of novels that are no longer public (does not commit)."""
    if not novel_ids:
        return
    from app.translator.job_models import TranslationTask
    from app.translator.jobs import ACTIVE_TASK_STATUSES
    active = select(TranslationTask.chapter_id).where(TranslationTask.novel_id.in_(list(novel_ids)),
                                                      TranslationTask.status.in_(ACTIVE_TASK_STATUSES))
    await db.execute(update(Chapter).where(Chapter.id.in_(active), Chapter.status == "translating")
                     .values(status="pending"))
    await db.execute(update(TranslationTask).where(TranslationTask.novel_id.in_(list(novel_ids)),
                                                   TranslationTask.status.in_(ACTIVE_TASK_STATUSES))
                     .values(status="cancelled", active_key=None, error="Truyện đã bị gỡ vì bản quyền.",
                             updated_at=utcnow()))


# --- Overview for the admin page -------------------------------------------------------

async def overview(db) -> dict:
    by_status = dict((await db.execute(select(Novel.rights_status, func.count(Novel.id))
                                       .group_by(Novel.rights_status))).all())
    by_visibility = dict((await db.execute(select(Novel.visibility, func.count(Novel.id))
                                           .group_by(Novel.visibility))).all())
    not_enough_public = int(await db.scalar(select(func.count(Novel.id)).where(
        Novel.rights_status.in_(NOT_ENOUGH), Novel.visibility == "public")) or 0)
    return {
        "total": sum(by_status.values()),
        "statuses": [{"key": key, "label": label, "help": help_text, "count": int(by_status.get(key, 0)),
                      "enough": key in GRANTING} for key, label, help_text in STATUSES],
        "visibility": {key: int(by_visibility.get(key, 0)) for key in VISIBILITIES},
        "not_enough_public": not_enough_public,
        "expiring": [{"id": r.id, "title": r.title_vi or r.title, "status": r.rights_status,
                      "expires_on": r.expires_on.isoformat()} for r in await expiring_soon(db)],
        "policy": await load_policy(db),
        "open_claims": int(await db.scalar(select(func.count(RightsClaim.id)).where(RightsClaim.status == "new")) or 0),
        "last_batch": await _last_batch(db),
    }


async def _last_batch(db):
    batch = await db.scalar(select(TakedownBatch).order_by(TakedownBatch.id.desc()).limit(1))
    return batch_dict(batch) if batch else None


def rights_dict(novel, record) -> dict:
    return {
        "id": novel.id, "title": novel.title_vi or novel.title, "title_raw": novel.title, "author": novel.author,
        "status": novel.rights_status or "unknown",
        "status_label": STATUS_LABELS.get(novel.rights_status or "unknown", novel.rights_status),
        "visibility": novel.visibility or "public", "batch_id": novel.takedown_batch_id,
        "translated": novel.translated_chapters or 0, "chapters": novel.total_chapters or 0,
        "views": novel.view_count or 0, "source_name": novel.source_name,
        "enough": allows_full_text(novel.rights_status, record.scope if record else "full_text",
                                   record.expires_on if record else None),
        "record": None if record is None else {
            "scope": record.scope, "grantor": record.grantor, "grantor_contact": record.grantor_contact,
            "agreement_ref": record.agreement_ref, "territory": record.territory,
            "starts_on": record.starts_on.isoformat() if record.starts_on else None,
            "expires_on": record.expires_on.isoformat() if record.expires_on else None,
            "on_expiry": record.on_expiry, "official_url": record.official_url,
            "evidence_url": record.evidence_url, "note": record.note, "updated_by": record.updated_by,
            "updated_at": record.updated_at.isoformat() if record.updated_at else None},
    }


async def official_url(db, novel_id):
    return await db.scalar(select(NovelRights.official_url).where(NovelRights.novel_id == novel_id))


# --- Copyright claims from the public form ---------------------------------------------

_NOVEL_IN_URL = re.compile(r"/(?:truyen|novel)/([^/?#]+)")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CLAIM_RELATIONSHIPS = {"owner": "Tác giả / chủ sở hữu", "agent": "Đại diện được uỷ quyền", "other": "Khác"}


def novel_id_from_url(page_url: str):
    match = _NOVEL_IN_URL.search(page_url or "")
    return parse_novel_ref(match.group(1)) if match else None


async def create_claim(db, payload: dict, actor_key=None) -> RightsClaim:
    """Store a claim and, when it names a work on this site, mark that work as disputed.

    A claim does not hide anything by itself: anyone can send one, so an admin decides. The work's
    status becomes "disputed" (only if the site held nothing better than "unknown"), which puts it in
    the next one-press takedown and on the admin's list."""
    if not EMAIL.match(payload.get("claimant_email") or ""):
        raise ValueError("Email không hợp lệ.")
    page_url = _https_or_none(payload.get("page_url"))
    evidence_url = _https_or_none(payload.get("evidence_url"))
    novel_id = novel_id_from_url(page_url)
    novel = await db.get(Novel, novel_id) if novel_id else None
    claim = RightsClaim(novel_id=novel.id if novel else None, page_url=page_url,
                        claimant_name=_clean(payload.get("claimant_name"), 150),
                        claimant_email=_clean(payload.get("claimant_email"), 255),
                        organization=_clean(payload.get("organization"), 255),
                        relationship_to_work=payload.get("relationship_to_work") or "other",
                        work_description=_clean(payload.get("work_description"), 4000),
                        evidence_url=evidence_url, actor_key=(actor_key or "")[:64] or None)
    db.add(claim)
    await db.flush()
    if novel is not None:
        db.add(event(novel, "claim", None, "new", "biểu mẫu khiếu nại", {"claim_id": claim.id}))
        if (novel.rights_status or "unknown") == "unknown":
            db.add(event(novel, "status", novel.rights_status, "disputed", "biểu mẫu khiếu nại", {"claim_id": claim.id}))
            novel.rights_status = "disputed"
    await db.commit()
    return claim


async def resolve_claim(db, claim_id: int, decision: str, actor: str, *, mode="hidden", admin_note=None) -> RightsClaim:
    claim = await db.get(RightsClaim, claim_id)
    if claim is None:
        raise LookupError("Không tìm thấy khiếu nại.")
    if decision not in ("accept", "reject"):
        raise ValueError("Quyết định không hợp lệ.")
    claim.status = "accepted" if decision == "accept" else "rejected"
    claim.admin_note = _clean(admin_note, 2000)
    claim.resolved_at = utcnow()
    claim.resolved_by = actor
    novel = await db.get(Novel, claim.novel_id) if claim.novel_id else None
    if novel is not None:
        db.add(event(novel, "claim", "new", claim.status, actor, {"claim_id": claim.id}))
        if decision == "accept":
            if novel.rights_status not in ("no_rights",):
                db.add(event(novel, "status", novel.rights_status, "no_rights", actor, {"claim_id": claim.id}))
                novel.rights_status = "no_rights"
            target = mode if mode in TAKEDOWN_MODES else "hidden"
            if novel.visibility == "public" or (target == "hidden" and novel.visibility == "info"):
                await set_visibility(db, novel, target, actor, reason=f"Chấp nhận khiếu nại #{claim.id}")
        elif novel.rights_status == "disputed":
            # Rejected: drop back to what the site knew before the claim (nothing).
            open_claims = int(await db.scalar(select(func.count(RightsClaim.id)).where(
                RightsClaim.novel_id == novel.id, RightsClaim.status == "new", RightsClaim.id != claim.id)) or 0)
            if not open_claims:
                db.add(event(novel, "status", "disputed", "unknown", actor, {"claim_id": claim.id}))
                novel.rights_status = "unknown"
    await db.commit()
    return claim


def claim_dict(claim: RightsClaim, title=None) -> dict:
    return {"id": claim.id, "novel_id": claim.novel_id, "novel_title": title, "page_url": claim.page_url,
            "claimant_name": claim.claimant_name, "claimant_email": claim.claimant_email,
            "organization": claim.organization, "relationship": claim.relationship_to_work,
            "relationship_label": CLAIM_RELATIONSHIPS.get(claim.relationship_to_work, claim.relationship_to_work),
            "work_description": claim.work_description, "evidence_url": claim.evidence_url, "status": claim.status,
            "admin_note": claim.admin_note, "created_at": claim.created_at.isoformat() if claim.created_at else None,
            "resolved_at": claim.resolved_at.isoformat() if claim.resolved_at else None,
            "resolved_by": claim.resolved_by}
