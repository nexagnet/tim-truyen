import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import MAX_CONCURRENT_TRANSLATIONS


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CrawlRequest(InputModel):
    url: str = Field(min_length=1, max_length=2000)
    title_vi: str | None = Field(default=None, min_length=1, max_length=255)
    # Opt out of cross-platform dedup to keep a second mirror on purpose.
    allow_duplicate: bool = False


class TranslateRequest(InputModel):
    start_chapter: int = Field(default=1, ge=1)
    end_chapter: int | None = Field(default=None, ge=1)
    concurrency: int = Field(default=MAX_CONCURRENT_TRANSLATIONS, ge=1, le=MAX_CONCURRENT_TRANSLATIONS)
    retranslate_completed: bool = False

    @model_validator(mode="after")
    def valid_range(self):
        if self.end_chapter is not None and self.end_chapter < self.start_chapter:
            raise ValueError("Chương cuối phải lớn hơn hoặc bằng chương đầu")
        return self


class BatchTranslateRequest(InputModel):
    novel_ids: list[int] | None = Field(default=None, max_length=100)
    policy: Literal["request_priority", "all_pending", "round_robin"] = "request_priority"
    concurrency: int = Field(default=MAX_CONCURRENT_TRANSLATIONS, ge=1, le=MAX_CONCURRENT_TRANSLATIONS)
    chapters_per_novel: int | None = Field(default=None, ge=1, le=500)


class TranslationLimitsRequest(InputModel):
    daily_token_limit: int = Field(ge=0, le=50_000_000, strict=True)


class SyncConfigRequest(InputModel):
    interval_minutes: int = Field(default=30, ge=5, le=1440)
    auto_translate: bool = False


class GlossaryCreate(InputModel):
    original_term: str = Field(min_length=1, max_length=255)
    translated_term: str = Field(min_length=1, max_length=255)
    note: str | None = Field(default=None, max_length=255)


class DiscoverHotRequest(InputModel):
    category: Literal["0", "1", "2"] = "2"
    count: int = Field(default=10, ge=1, le=20)


class CommentCreate(InputModel):
    user_name: str = Field(default="Đạo Hữu Vô Danh", min_length=1, max_length=100)
    user_avatar: Literal["🧙‍♂️", "⚔️", "🐉", "🌸", "🔥", "📜", "⚡"] = "🧙‍♂️"
    content: str = Field(min_length=1, max_length=5000)
    chapter_index: int | None = Field(default=None, ge=1)
    # Honeypot: the forms render this input hidden, so only a script that fills every field sets it.
    website: str = Field(default="", max_length=200)
    turnstile_token: str = Field(default="", max_length=2048)
    # One level of replies: the id of a top-level comment on the same novel and chapter.
    parent_id: int | None = Field(default=None, ge=1)


class CommentReport(InputModel):
    reason: str = Field(default="", max_length=100)


class ProposalImportRequest(InputModel):
    # Rows are validated one by one (a bad row is reported, not fatal), so only the envelope is strict here.
    rows: list[Any] = Field(max_length=100)


class AiStoryImportRequest(BaseModel):
    """The `nie-web-export/1` file as NIE writes it. Fields NIE adds later must not break an import, so extras are allowed;
    the content is checked chapter by chapter in app/ai_stories.py."""
    model_config = ConfigDict(extra="allow")
    format: str = Field(max_length=40)
    ai_generated: bool
    novel: dict[str, Any]
    chapters: list[Any] = Field(max_length=300)


class ProposalReviewRequest(InputModel):
    note: str | None = Field(default=None, max_length=255)


class ChapterKindRequest(InputModel):
    kind: Literal["story", "notice", "image"]
    # False hands the chapter back to the automatic classifier on the next sync or cleanup.
    manual: bool = True


# --- Copyright management (app/rights.py) ---

RightsStatus = Literal["unknown", "no_rights", "requested", "disputed", "expired", "permission", "licensed",
                       "partner", "public_domain", "original"]
NotEnoughStatus = Literal["unknown", "no_rights", "requested", "disputed", "expired"]


class RightsUpdate(InputModel):
    status: RightsStatus
    scope: Literal["full_text", "info_only"] = "full_text"
    grantor: str | None = Field(default=None, max_length=255)
    grantor_contact: str | None = Field(default=None, max_length=255)
    agreement_ref: str | None = Field(default=None, max_length=255)
    territory: str | None = Field(default=None, max_length=100)
    starts_on: datetime.date | None = None
    expires_on: datetime.date | None = None
    on_expiry: Literal["info", "hidden"] = "hidden"
    official_url: str | None = Field(default=None, max_length=500)
    evidence_url: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=4000)


class VisibilityUpdate(InputModel):
    visibility: Literal["public", "info", "hidden"]
    reason: str | None = Field(default=None, max_length=255)
    # Showing the full text of a work whose recorded rights are not enough needs a second, explicit yes.
    override: bool = False


class RightsBulkStatus(InputModel):
    novel_ids: list[int] = Field(min_length=1, max_length=1000)
    status: RightsStatus


class TakedownRequest(InputModel):
    statuses: list[NotEnoughStatus] = Field(default_factory=list, max_length=10)
    mode: Literal["hidden", "info"] = "hidden"


class TakedownConfirm(TakedownRequest):
    token: str = Field(min_length=8, max_length=64)
    # The admin types this word, so a stray click can never take the library down.
    confirm_word: str = Field(max_length=20)
    note: str | None = Field(default=None, max_length=255)


class RightsPolicyUpdate(InputModel):
    strict: bool


class RightsClaimCreate(InputModel):
    page_url: str = Field(min_length=8, max_length=500)
    claimant_name: str = Field(min_length=2, max_length=150)
    claimant_email: str = Field(min_length=5, max_length=255)
    organization: str | None = Field(default=None, max_length=255)
    relationship_to_work: Literal["owner", "agent", "other"] = "owner"
    work_description: str = Field(min_length=10, max_length=4000)
    evidence_url: str | None = Field(default=None, max_length=500)
    good_faith: bool
    website: str = Field(default="", max_length=200)
    turnstile_token: str = Field(default="", max_length=2048)


class RightsClaimResolve(InputModel):
    decision: Literal["accept", "reject"]
    # On accept: hide the work at once (default), or keep an info page.
    mode: Literal["hidden", "info"] = "hidden"
    admin_note: str | None = Field(default=None, max_length=2000)


class LookupDecision(InputModel):
    """Admin's verdict on one video (find-by-video): the work it reviews, or that it has none."""
    status: Literal["solved", "not_found", "not_novel"]
    work_id: int | None = Field(default=None, ge=1)


class LookupSiteUpdate(InputModel):
    enabled: bool | None = None
    licensed: bool | None = None
    name: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)
    ads_level: int | None = Field(default=None, ge=0, le=2)


class LookupLinkStatus(InputModel):
    status: Literal["alive", "hidden", "takedown"]
