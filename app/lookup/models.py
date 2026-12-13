"""Bảng cho tính năng tìm truyện qua video (docs/TIM-TRUYEN-QUA-VIDEO.md, mục 4).

Toàn bộ là bảng mới, tạo bằng create_all trên SQLite lẫn Postgres. Dữ liệu trong
đây đến từ video và trang khác nên là dữ liệu không tin cậy: chỉ hiển thị qua
auto-escape hoặc textContent.
"""
import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint

from app.database import Base


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


# Giá trị hợp lệ, dùng chung cho kiểm tra đầu vào và test.
PLATFORMS = ("youtube", "tiktok")
SOLUTION_STATUSES = ("solved", "candidates", "not_found", "not_novel")
SOLUTION_SOURCES = ("pre", "live", "reader", "admin")
NAME_KINDS = ("vi_title", "hv_title", "zh_title", "keyword", "character", "author")
LINK_KINDS = ("licensed", "human", "convert", "machine", "unknown")
LINK_STATUSES = ("alive", "dead", "hidden", "takedown")
REQUEST_STATUSES = ("queued", "working", "done", "failed")


class Work(Base):
    """Một tác phẩm gốc. novel_id nối với truyện sẵn có trên web nếu có."""
    __tablename__ = "lookup_works"

    id = Column(Integer, primary_key=True)
    work_key = Column(String(64), nullable=False, unique=True)
    title_zh = Column(String(255), nullable=True)
    title_hv = Column(String(255), nullable=True)
    title_vi = Column(String(255), nullable=True)
    author_zh = Column(String(255), nullable=True)
    author_hv = Column(String(255), nullable=True)
    origin = Column(String(40), nullable=True)
    chapters_origin = Column(Integer, nullable=True)
    state = Column(String(20), nullable=True)
    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class WorkName(Base):
    """Một cách gọi truyện: tên Việt, Hán Việt, tên Trung, từ khóa, tên nhân vật, tác giả."""
    __tablename__ = "lookup_work_names"
    __table_args__ = (
        UniqueConstraint("work_id", "kind", "norm", name="uq_lookup_work_name"),
        Index("ix_lookup_work_names_kind_norm", "kind", "norm"),
    )

    id = Column(Integer, primary_key=True)
    work_id = Column(Integer, ForeignKey("lookup_works.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    name = Column(String(255), nullable=False)
    norm = Column(String(255), nullable=False)
    source = Column(String(20), nullable=False, default="radar")
    confirmed = Column(Boolean, nullable=False, default=False)
    weight = Column(Float, nullable=False, default=1.0)
    created_at = Column(DateTime, default=utcnow)


class VideoSolution(Base):
    """Một video đã xử lý, khóa theo nền tảng và mã video."""
    __tablename__ = "lookup_video_solutions"
    __table_args__ = (UniqueConstraint("platform", "video_id", name="uq_lookup_video"),)

    id = Column(Integer, primary_key=True)
    platform = Column(String(10), nullable=False)
    video_id = Column(String(64), nullable=False)
    url = Column(String(500), nullable=False)
    channel_id = Column(String(100), nullable=True)
    channel_name = Column(String(255), nullable=True)
    title_seen = Column(String(500), nullable=True)
    status = Column(String(20), nullable=False, index=True)
    work_id = Column(Integer, ForeignKey("lookup_works.id", ondelete="SET NULL"), nullable=True, index=True)
    confidence = Column(Float, nullable=True)
    evidence = Column(Text, nullable=True)        # JSON: tín hiệu nào khớp
    source = Column(String(10), nullable=False, default="pre")
    viral_score = Column(Float, nullable=True)
    solved_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class SolutionCandidate(Base):
    """Một ứng viên khi video chưa chắc chắn."""
    __tablename__ = "lookup_solution_candidates"
    __table_args__ = (UniqueConstraint("solution_id", "work_id", name="uq_lookup_candidate"),)

    id = Column(Integer, primary_key=True)
    solution_id = Column(Integer, ForeignKey("lookup_video_solutions.id", ondelete="CASCADE"), nullable=False, index=True)
    work_id = Column(Integer, ForeignKey("lookup_works.id", ondelete="CASCADE"), nullable=False)
    rank = Column(Integer, nullable=False, default=1)
    score = Column(Float, nullable=True)
    reason = Column(String(500), nullable=True)


class ReaderChoice(Base):
    """Một phiếu của người đọc. work_id rỗng nghĩa là "không phải truyện nào"."""
    __tablename__ = "lookup_reader_choices"
    __table_args__ = (UniqueConstraint("solution_id", "voter_hash", name="uq_lookup_choice_voter"),)

    id = Column(Integer, primary_key=True)
    solution_id = Column(Integer, ForeignKey("lookup_video_solutions.id", ondelete="CASCADE"), nullable=False, index=True)
    work_id = Column(Integer, ForeignKey("lookup_works.id", ondelete="CASCADE"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    voter_hash = Column(String(64), nullable=False)   # hash, không lưu IP
    created_at = Column(DateTime, default=utcnow)


class LookupRequest(Base):
    """Một yêu cầu giải gấp, chờ cầu nối trên PC nhận (có lease)."""
    __tablename__ = "lookup_requests"
    __table_args__ = (UniqueConstraint("platform", "video_id", name="uq_lookup_request"),)

    id = Column(Integer, primary_key=True)
    platform = Column(String(10), nullable=False)
    video_id = Column(String(64), nullable=False)
    url = Column(String(500), nullable=False)
    status = Column(String(10), nullable=False, default="queued", index=True)
    lease_owner = Column(String(100), nullable=True)
    lease_until = Column(DateTime, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(String(500), nullable=True)
    notify_user_ids = Column(Text, nullable=True)     # JSON list
    # Link rút gọn TikTok: mã video thật mà máy ở nhà mở ra được.
    resolved_video_id = Column(String(64), nullable=True)
    requested_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class VnSite(Base):
    """Một trang đọc truyện tiếng Việt. Chỉ dùng khi người duyệt đã bật."""
    __tablename__ = "lookup_vn_sites"

    id = Column(Integer, primary_key=True)
    host = Column(String(255), nullable=False, unique=True)
    name = Column(String(255), nullable=True)
    licensed = Column(Boolean, nullable=False, default=False)
    enabled = Column(Boolean, nullable=False, default=False)
    robots_ok = Column(Boolean, nullable=True)
    blocked_since = Column(DateTime, nullable=True)
    ads_level = Column(Integer, nullable=True)        # 0 ít, 2 nhiều
    note = Column(String(500), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow)


class VnLink(Base):
    """Một link đọc một truyện ở một trang."""
    __tablename__ = "lookup_vn_links"
    __table_args__ = (UniqueConstraint("url", name="uq_lookup_link_url"),)

    id = Column(Integer, primary_key=True)
    work_id = Column(Integer, ForeignKey("lookup_works.id", ondelete="CASCADE"), nullable=False, index=True)
    site_id = Column(Integer, ForeignKey("lookup_vn_sites.id", ondelete="CASCADE"), nullable=False, index=True)
    url = Column(String(500), nullable=False)
    title_seen = Column(String(255), nullable=True)
    author_seen = Column(String(255), nullable=True)
    chapters = Column(Integer, nullable=True)
    state = Column(String(20), nullable=True)         # full, ongoing
    kind = Column(String(10), nullable=False, default="unknown")
    chapters_per_week = Column(Float, nullable=True)
    last_update = Column(DateTime, nullable=True)
    status = Column(String(10), nullable=False, default="alive", index=True)
    fail_count = Column(Integer, nullable=False, default=0)
    report_count = Column(Integer, nullable=False, default=0)
    last_ok_at = Column(DateTime, nullable=True)
    last_checked_at = Column(DateTime, nullable=True)
    score = Column(Float, nullable=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


class LinkCheck(Base):
    """Một lần kiểm link (giữ 90 ngày)."""
    __tablename__ = "lookup_link_checks"

    id = Column(Integer, primary_key=True)
    link_id = Column(Integer, ForeignKey("lookup_vn_links.id", ondelete="CASCADE"), nullable=False, index=True)
    checked_at = Column(DateTime, default=utcnow, index=True)
    http_status = Column(Integer, nullable=True)
    chapters = Column(Integer, nullable=True)
    ok = Column(Boolean, nullable=False, default=False)
