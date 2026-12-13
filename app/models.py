import datetime
from sqlalchemy import Boolean, Column, Date, Integer, String, Text, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy import false
from sqlalchemy.orm import relationship
from app.database import Base

class Novel(Base):
    __tablename__ = "novels"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False, index=True)
    title_vi = Column(String(255), nullable=True)
    author = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    # Vietnamese synopsis (written by scripts/vietnamize.py); the page prefers it over the source's Chinese text.
    description_vi = Column(Text, nullable=True)
    # Accent-free title/author text that search matches against; kept in step by the listeners below.
    search_text = Column(Text, nullable=True)
    cover_url = Column(String(500), nullable=True)
    source_url = Column(String(500), nullable=False)
    source_name = Column(String(100), default="piaotia")
    # Fingerprint of (normalized title, normalized author). Mirrors of the same
    # work across platforms share it, so imports can refuse to duplicate a book.
    work_key = Column(String(64), nullable=True, index=True)
    total_chapters = Column(Integer, default=0)
    translated_chapters = Column(Integer, default=0)
    favorite_count = Column(Integer, default=0)
    request_count = Column(Integer, default=0)
    view_count = Column(Integer, default=0, server_default="0")
    # Running totals of the 1-5 star ratings; the average is rating_sum / rating_count.
    rating_sum = Column(Integer, nullable=False, default=0, server_default="0")
    rating_count = Column(Integer, nullable=False, default=0, server_default="0")
    # Genre comes from the ranking section a novel was discovered under: the
    # per-novel info page leaves its own category field blank.
    category = Column(String(40), nullable=True, index=True)
    source_status = Column(String(20), nullable=True)
    # The source publishes its own popularity counters. They are a snapshot, so
    # source_stats_at records when, and the reader is told.
    source_favorites = Column(Integer, nullable=True)
    source_recommends = Column(Integer, nullable=True)
    source_monthly_recommends = Column(Integer, nullable=True)
    source_word_count = Column(Integer, nullable=True)
    source_stats_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    # Copyright state (see app/rights.py and docs/RIGHTS.md). rights_status says what the site holds
    # for this work; visibility is what readers get: "public" (full text), "info" (title, author,
    # synopsis and a link to the official source) or "hidden" (410 everywhere). A takedown only
    # changes visibility, never deletes a row, so it can be undone.
    rights_status = Column(String(20), nullable=False, default="unknown", server_default="unknown")
    visibility = Column(String(10), nullable=False, default="public", server_default="public")
    visibility_changed_at = Column(DateTime, nullable=True)
    # The takedown batch that removed it (NULL when it is visible or was hidden by hand).
    takedown_batch_id = Column(Integer, nullable=True)

    chapters = relationship("Chapter", back_populates="novel", cascade="all, delete-orphan", order_by="Chapter.chapter_index")
    glossaries = relationship("Glossary", back_populates="novel", cascade="all, delete-orphan")
    comments = relationship("Comment", back_populates="novel", cascade="all, delete-orphan", order_by="desc(Comment.created_at)")

    __table_args__ = (
        UniqueConstraint("source_url", name="uq_novel_source_url"),
    )


class Chapter(Base):
    __tablename__ = "chapters"

    id = Column(Integer, primary_key=True, index=True)
    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False, index=True)
    chapter_index = Column(Integer, nullable=False, index=True)
    chapter_title_raw = Column(String(255), nullable=False)
    chapter_title_vi = Column(String(255), nullable=True)
    url = Column(String(500), nullable=False)
    content_raw = Column(Text, nullable=True)
    content_vi = Column(Text, nullable=True)
    raw_hash = Column(String(64), nullable=True)
    raw_fetched_at = Column(DateTime, nullable=True)
    source_changed = Column(Boolean, nullable=False, default=False, server_default="0")
    status = Column(String(50), default="pending", index=True) # pending, translating, completed, error
    # 'story', or an author's note ('notice': leave, thanks, vote begging) or an
    # illustration page ('image'). Only 'story' chapters are queued for translation.
    kind = Column(String(16), nullable=False, default="story", server_default="story")
    # An admin decided ``kind`` by hand; automatic classification leaves it alone.
    kind_manual = Column(Boolean, nullable=False, default=False, server_default="0")
    # The stored raw is part of the chapter (a page of several); fetch it again.
    needs_refetch = Column(Boolean, nullable=False, default=False, server_default="0")
    error_msg = Column(Text, nullable=True)
    translated_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    novel = relationship("Novel", back_populates="chapters")

    __table_args__ = (
        Index("ix_novel_chapter_index", "novel_id", "chapter_index"),
        UniqueConstraint("novel_id", "chapter_index", name="uq_chapter_index"),
        UniqueConstraint("novel_id", "url", name="uq_chapter_source"),
    )


class Glossary(Base):
    __tablename__ = "glossaries"

    id = Column(Integer, primary_key=True, index=True)
    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), nullable=True, index=True) # Null for global glossary
    original_term = Column(String(255), nullable=False, index=True)
    translated_term = Column(String(255), nullable=False)
    note = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    novel = relationship("Novel", back_populates="glossaries")


class Comment(Base):
    __tablename__ = "comments"

    id = Column(Integer, primary_key=True, index=True)
    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), nullable=False, index=True)
    chapter_index = Column(Integer, nullable=True, index=True) # Null for novel-level comments
    user_name = Column(String(100), default="Đạo Hữu Vô Danh")
    user_avatar = Column(String(50), default="🧙‍♂️")
    content = Column(Text, nullable=False)
    likes = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    # Moderation: hidden comments stay in the table (an admin can restore them) but are never served.
    hidden = Column(Boolean, nullable=False, default=False, server_default=false())
    # Keyed hash of the poster's address; lets the duplicate check and the admin see who flooded.
    actor_key = Column(String(64), nullable=True)
    # Author's reader account (NULL for a guest or once the account is deleted) and, for a reply, the comment it answers.
    user_id = Column(Integer, nullable=True)
    parent_id = Column(Integer, nullable=True)

    novel = relationship("Novel", back_populates="comments")


class CommentReport(Base):
    __tablename__ = "comment_reports"
    __table_args__ = (UniqueConstraint("comment_id", "actor_key", name="uq_report_once"),)

    id = Column(Integer, primary_key=True)
    comment_id = Column(Integer, ForeignKey("comments.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_key = Column(String(64), nullable=False)
    reason = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class NovelCard(Base):
    """Short Vietnamese description of what a novel is about, written once at
    ingest time by an operator-run script. Idea search reads these instead of
    the raw (Chinese) synopsis, so the reader's wording and the card share a
    language. Kept apart from ``novels`` so the hot table does not grow."""
    __tablename__ = "novel_cards"

    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    card = Column(Text, nullable=False)
    source_hash = Column(String(64), nullable=False)
    model = Column(String(60), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class NovelProposal(Base):
    """A novel suggested by an outside tool (the radar) that nobody has approved yet.

    Holds only what the radar claims: a source URL and a few descriptive strings.
    A row never starts a crawl or a translation by itself; an admin approves it,
    imports the catalog, and translation stays a separate manual decision."""
    __tablename__ = "novel_proposals"

    id = Column(Integer, primary_key=True, index=True)
    source_url = Column(String(500), nullable=False, unique=True)
    source_name = Column(String(100), nullable=True)
    title_zh = Column(String(255), nullable=False)
    title_vi = Column(String(255), nullable=True)
    author = Column(String(255), nullable=True)
    blurb = Column(Text, nullable=True)
    evidence = Column(Text, nullable=True)      # JSON text: video URL, match score, genre... shown to the reviewer
    origin = Column(String(40), default="radar")
    status = Column(String(20), default="proposed", index=True)   # proposed, approved, rejected, imported, duplicate
    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="SET NULL"), nullable=True)
    note = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    reviewed_at = Column(DateTime, nullable=True)


class NovelRights(Base):
    """What the site holds for one work: the paper trail behind novels.rights_status.

    One row per novel, created the first time an admin records something. Absent row = nothing
    recorded (status "unknown"). Dates are calendar days in the site's own time zone."""
    __tablename__ = "novel_rights"

    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    # full_text: may publish the translation in full; info_only: may only show the info page.
    scope = Column(String(20), nullable=False, default="full_text")
    grantor = Column(String(255), nullable=True)            # who granted it: author, publisher, team
    grantor_contact = Column(String(255), nullable=True)
    agreement_ref = Column(String(255), nullable=True)      # contract number, email subject, ...
    territory = Column(String(100), nullable=True)
    starts_on = Column(Date, nullable=True)
    expires_on = Column(Date, nullable=True)
    # What readers get once expires_on has passed: "info" or "hidden".
    on_expiry = Column(String(10), nullable=False, default="hidden")
    official_url = Column(String(500), nullable=True)       # where an info page sends readers
    evidence_url = Column(String(500), nullable=True)       # contract scan, email, page (e.g. Drive link)
    note = Column(Text, nullable=True)
    updated_by = Column(String(100), nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class TakedownBatch(Base):
    """One press of the takedown button: what was selected, how many, and whether it was undone."""
    __tablename__ = "takedown_batches"

    id = Column(Integer, primary_key=True)
    mode = Column(String(10), nullable=False)               # "info" or "hidden"
    statuses = Column(Text, nullable=False)                 # JSON list of rights statuses selected
    novel_count = Column(Integer, nullable=False, default=0)
    chapter_count = Column(Integer, nullable=False, default=0)
    translated_count = Column(Integer, nullable=False, default=0)
    actor = Column(String(100), nullable=False)
    note = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    restored_at = Column(DateTime, nullable=True)
    restored_by = Column(String(100), nullable=True)


class RightsEvent(Base):
    """Append-only history: every status change, takedown, restore and expiry, with who did it.

    novel_id is a plain column (no foreign key) so the record outlives a deleted novel."""
    __tablename__ = "rights_events"

    id = Column(Integer, primary_key=True)
    novel_id = Column(Integer, nullable=True, index=True)
    novel_title = Column(String(255), nullable=True)
    batch_id = Column(Integer, nullable=True, index=True)
    action = Column(String(30), nullable=False)             # status, visibility, takedown, restore, expire, claim
    old_value = Column(String(40), nullable=True)
    new_value = Column(String(40), nullable=True)
    detail = Column(Text, nullable=True)
    actor = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)


class RightsClaim(Base):
    """A copyright complaint sent through the public form, waiting for an admin."""
    __tablename__ = "rights_claims"

    id = Column(Integer, primary_key=True)
    novel_id = Column(Integer, nullable=True, index=True)
    page_url = Column(String(500), nullable=False)
    claimant_name = Column(String(150), nullable=False)
    claimant_email = Column(String(255), nullable=False)
    organization = Column(String(255), nullable=True)
    relationship_to_work = Column(String(30), nullable=False)  # owner, agent, other
    work_description = Column(Text, nullable=False)
    evidence_url = Column(String(500), nullable=True)
    status = Column(String(20), nullable=False, default="new", index=True)  # new, accepted, rejected
    admin_note = Column(Text, nullable=True)
    actor_key = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(100), nullable=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True)
    key = Column(String(100), unique=True, nullable=False)
    value = Column(Text, nullable=True)


class AdminSession(Base):
    __tablename__ = "admin_sessions"
    token_hash = Column(String(64), primary_key=True)
    csrf_token = Column(String(64), nullable=False)
    username = Column(String(100), nullable=False)
    credential_version = Column(String(64), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


class Interaction(Base):
    __tablename__ = "interactions"
    key = Column(String(64), primary_key=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    username = Column(String(100), nullable=False)
    action = Column(String(255), nullable=False)
    status_code = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None), index=True)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(100), nullable=True)
    avatar = Column(String(50), default="🧙‍♂️")
    data_json = Column(Text, default="{}")
    # Optional. Only a verified address is used to send a password reset.
    email = Column(String(255), nullable=True)
    email_verified_at = Column(DateTime, nullable=True)
    # Opt-in weekly email about new translated chapters of the reader's favourites (sent by scripts/send_digest.py).
    digest_enabled = Column(Boolean, nullable=False, default=False, server_default=false())
    digest_sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
    updated_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None),
                        onupdate=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    sessions = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")
    identities = relationship("UserIdentity", back_populates="user", cascade="all, delete-orphan")
    tokens = relationship("EmailToken", back_populates="user", cascade="all, delete-orphan")

    __table_args__ = (Index("uq_users_email", "email", unique=True),)


class UserSession(Base):
    __tablename__ = "user_sessions"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    csrf_token = Column(String(64), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    user = relationship("User", back_populates="sessions")


class UserIdentity(Base):
    """A sign-in method linked to a reader account (today: Google). Never merged by email."""
    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_identity_subject"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(20), nullable=False)
    subject = Column(String(255), nullable=False)
    email = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    user = relationship("User", back_populates="identities")


class EmailToken(Base):
    """One-time token mailed to a reader (purpose "reset" or "verify"); only its hash is stored."""
    __tablename__ = "email_tokens"

    token_hash = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String(10), nullable=False)
    email = Column(String(255), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    user = relationship("User", back_populates="tokens")


class NovelDailyView(Base):
    """Readers per novel per day (one per visitor), so 7- and 30-day charts need one small table, not a log."""
    __tablename__ = "novel_daily_views"

    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    day = Column(Date, primary_key=True)
    views = Column(Integer, nullable=False, default=0)


class NovelRating(Base):
    """One 1-5 star rating per reader account and novel."""
    __tablename__ = "novel_ratings"

    novel_id = Column(Integer, ForeignKey("novels.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    stars = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


from sqlalchemy import event  # noqa: E402
from app.textfold import search_text as _search_text  # noqa: E402


@event.listens_for(Novel, "before_insert")
@event.listens_for(Novel, "before_update")
def _refresh_search_text(mapper, connection, target):
    target.search_text = _search_text(target.title_vi, target.title, target.author)
