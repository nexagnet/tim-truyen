"""Copyright management: rights register, one-press takedown, restore, expiry, claims (app/rights.py)."""
import datetime

import httpx
import pytest
from sqlalchemy import func, select, text

from app import config, rights
from app.database import Base, engine, migrate_novels
from app.main import app
from app.models import Chapter, Novel, NovelRights, RightsClaim, RightsEvent, TakedownBatch
from app.urls import novel_path

pytestmark = pytest.mark.asyncio


async def add(db, title, *, translated=True, **fields):
    novel = Novel(title=title, title_vi=fields.pop("title_vi", title),
                  source_url=f"https://www.piaotia.com/html/7/{abs(hash(title)) % 10**7}/index.html",
                  total_chapters=1, translated_chapters=1 if translated else 0, **fields)
    db.add(novel)
    await db.flush()
    db.add(Chapter(novel_id=novel.id, chapter_index=1, chapter_title_raw="第一章", chapter_title_vi="Chương 1",
                   url=novel.source_url.replace("index", "1"), content_raw="原文",
                   content_vi="Nội dung" if translated else None, status="completed" if translated else "pending"))
    await db.commit()
    return novel


def anonymous():
    """A visitor without the admin cookie (the client fixture is shared with admin_client)."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def takedown(admin_client, statuses=None, mode="hidden"):
    body = {"statuses": statuses or [], "mode": mode}
    preview = (await admin_client.post("/api/admin/rights/takedown/preview", json=body)).json()
    response = await admin_client.post("/api/admin/rights/takedown", json={**body, "token": preview["token"], "confirm_word": "GỠ"})
    assert response.status_code == 200, response.text
    return preview, response.json()


# --- defaults and migration ------------------------------------------------------------------------------------

async def test_existing_and_new_novels_start_unknown_and_public(db, sample_novel):
    await db.refresh(sample_novel)
    assert (sample_novel.rights_status, sample_novel.visibility) == ("unknown", "public")


async def test_rights_columns_are_added_to_an_old_novels_table():
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE novels"))
            await connection.execute(text("CREATE TABLE novels (id INTEGER PRIMARY KEY, title VARCHAR(255), source_url VARCHAR(500))"))
            await connection.execute(text("INSERT INTO novels (title, source_url) VALUES ('a', 'u')"))
            await migrate_novels(connection)
            row = (await connection.execute(text("SELECT rights_status, visibility, takedown_batch_id FROM novels"))).one()
        assert tuple(row) == ("unknown", "public", None)
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)


def test_allows_full_text_rules():
    day = datetime.date(2026, 12, 13)
    assert rights.allows_full_text("licensed", "full_text", day, day)
    assert not rights.allows_full_text("licensed", "full_text", day - datetime.timedelta(days=1), day)
    assert not rights.allows_full_text("licensed", "info_only", None, day)
    assert rights.allows_full_text("public_domain", "full_text", day - datetime.timedelta(days=9), day)
    assert not rights.allows_full_text("unknown")


# --- the one-press takedown --------------------------------------------------------------------------------------

async def test_takedown_hides_every_work_without_rights_everywhere(admin_client, db, monkeypatch):
    monkeypatch.setattr(config, "SITE_URL", "https://tim-truyen.win")
    gone = await add(db, "无权", title_vi="Truyện Không Quyền")
    kept = await add(db, "有权", title_vi="Truyện Có Quyền")
    await admin_client.put(f"/api/admin/rights/novels/{kept.id}", json={"status": "licensed", "grantor": "Tác giả"})

    preview, result = await takedown(admin_client)
    assert preview["novel_count"] == 1 and preview["sample"][0]["id"] == gone.id
    assert preview["translated_count"] == 1 and result["novel_count"] == 1

    async with anonymous() as client:
        await check_removed_everywhere(client, gone, kept)


async def check_removed_everywhere(client, gone, kept):
    path = f"/truyen/truyen-khong-quyen-{gone.id}"
    assert (await client.get(path)).status_code == 410
    assert (await client.get(path + "/chuong-1")).status_code == 410
    assert (await client.get(f"/novel/{gone.id}")).status_code == 410
    for api in (f"/api/novels/{gone.id}/chapters", f"/api/novels/{gone.id}/comments",
                f"/api/novels/{gone.id}/download?format=txt"):
        response = await client.get(api)
        assert response.status_code == 410 and response.json()["removed"] is True, api
    assert (await client.get(f"/sitemap/novel/{gone.id}.xml")).status_code == 410
    for page in ("/", "/bang-xep-hang", "/tim-kiem?q=Truy%E1%BB%87n", "/sitemap/novels.xml", "/sitemap.xml"):
        body = (await client.get(page)).text
        assert "Không Quyền" not in body and f"/novel/{gone.id}.xml" not in body, page
    search = (await client.get("/api/novels/search?q=Truy%E1%BB%87n")).text
    assert "Không Quyền" not in search and "Có Quyền" in search
    assert (await client.get(f"/truyen/truyen-co-quyen-{kept.id}/chuong-1")).status_code == 200


async def test_removed_page_is_not_cached_long_and_not_indexed(admin_client, db):
    gone = await add(db, "缓存")
    await takedown(admin_client)
    async with anonymous() as visitor:
        response = await visitor.get(f"/truyen/x-{gone.id}")
    assert response.status_code == 410
    assert "noindex" in response.headers["x-robots-tag"]
    assert "s-maxage=300" in response.headers["cache-control"]
    assert "缓存" not in response.text  # the removed title is not repeated


async def test_info_mode_keeps_the_page_without_any_chapter(admin_client, db):
    novel = await add(db, "信息", title_vi="Chỉ Thông Tin")
    await admin_client.put(f"/api/admin/rights/novels/{novel.id}", json={
        "status": "requested", "official_url": "https://book.qidian.com/info/1"})
    await takedown(admin_client, mode="info")
    async with anonymous() as client:
        await check_info_page(client, novel)


async def check_info_page(client, novel):
    page = await client.get(f"/truyen/chi-thong-tin-{novel.id}")
    assert page.status_code == 200
    assert "chưa đủ quyền" in page.text and "https://book.qidian.com/info/1" in page.text
    assert f"chuong-1" not in page.text
    reader = await client.get(f"/truyen/chi-thong-tin-{novel.id}/chuong-1")
    assert reader.status_code == 410 and "https://book.qidian.com/info/1" in reader.text
    assert "Chỉ Thông Tin" in (await client.get("/tim-kiem", params={"q": "Chỉ Thông Tin"})).text  # still listed, with an info badge
    assert "Chỉ Thông Tin" not in (await client.get("/")).text  # but never featured as something to read
    assert (await client.get(f"/sitemap/novel/{novel.id}.xml")).status_code == 410


async def test_restore_puts_every_work_back_as_it_was(admin_client, client, db):
    public = await add(db, "甲")
    info = await add(db, "乙", visibility="info")
    _, result = await takedown(admin_client)
    await db.refresh(public)
    await db.refresh(info)
    assert (public.visibility, info.visibility) == ("hidden", "hidden")
    restored = (await admin_client.post(f"/api/admin/rights/batches/{result['batch_id']}/restore")).json()
    assert restored["restored"] == 2
    await db.refresh(public)
    await db.refresh(info)
    assert (public.visibility, info.visibility) == ("public", "info")
    async with anonymous() as visitor:
        assert (await visitor.get(novel_path(public) + "/chuong-1")).status_code == 200
    again = (await admin_client.post(f"/api/admin/rights/batches/{result['batch_id']}/restore")).json()
    assert again["already"] is True
    actions = (await db.scalars(select(RightsEvent.action).where(RightsEvent.novel_id == public.id))).all()
    assert "takedown" in actions and "restore" in actions


async def test_restore_leaves_a_work_changed_since_the_takedown(admin_client, db):
    novel = await add(db, "改")
    _, result = await takedown(admin_client)
    await admin_client.post(f"/api/admin/rights/novels/{novel.id}/visibility", json={"visibility": "info"})
    restored = (await admin_client.post(f"/api/admin/rights/batches/{result['batch_id']}/restore")).json()
    assert restored["restored"] == 0
    await db.refresh(novel)
    assert novel.visibility == "info"


async def test_takedown_needs_a_fresh_preview_and_the_typed_word(admin_client, db):
    await add(db, "一")
    preview = (await admin_client.post("/api/admin/rights/takedown/preview", json={})).json()
    no_word = await admin_client.post("/api/admin/rights/takedown", json={"token": preview["token"], "confirm_word": "ok"})
    assert no_word.status_code == 422
    await add(db, "二")  # the library changed after the preview
    stale = await admin_client.post("/api/admin/rights/takedown", json={"token": preview["token"], "confirm_word": "gỡ"})
    assert stale.status_code == 409
    assert await db.scalar(select(func.count(TakedownBatch.id))) == 0


async def test_takedown_cannot_target_works_with_rights(admin_client):
    response = await admin_client.post("/api/admin/rights/takedown/preview", json={"statuses": ["licensed"]})
    assert response.status_code == 422


async def test_takedown_only_the_chosen_statuses(admin_client, db):
    unknown = await add(db, "未知")
    disputed = await add(db, "争议", rights_status="disputed")
    preview, _ = await takedown(admin_client, ["disputed"])
    assert preview["novel_count"] == 1
    await db.refresh(unknown)
    await db.refresh(disputed)
    assert (unknown.visibility, disputed.visibility) == ("public", "hidden")


async def test_rights_admin_needs_login(client, sample_novel):
    assert (await client.get("/api/admin/rights/overview")).status_code == 401
    assert (await client.post("/api/admin/rights/takedown/preview", json={})).status_code in (401, 403)
    page = await client.get("/admin/ban-quyen", follow_redirects=False)
    assert page.status_code == 303


async def test_admin_page_and_overview_render(admin_client, db):
    await add(db, "页")
    page = await admin_client.get("/admin/ban-quyen")
    assert page.status_code == 200 and "Gỡ mọi truyện chưa đủ quyền" in page.text
    overview = (await admin_client.get("/api/admin/rights/overview")).json()
    assert overview["not_enough_public"] == 1 and overview["visibility"]["public"] == 1
    listing = (await admin_client.get("/api/admin/rights/novels?status=not_enough")).json()
    assert listing["total"] == 1 and listing["items"][0]["enough"] is False


# --- one work --------------------------------------------------------------------------------------------------

async def test_update_rights_validates_and_records_history(admin_client, db):
    novel = await add(db, "记")
    bad = await admin_client.put(f"/api/admin/rights/novels/{novel.id}", json={
        "status": "licensed", "starts_on": "2026-12-01", "expires_on": "2026-11-01"})
    assert bad.status_code == 422
    bad_url = await admin_client.put(f"/api/admin/rights/novels/{novel.id}", json={
        "status": "licensed", "evidence_url": "javascript:alert(1)"})
    assert bad_url.status_code == 422
    ok = await admin_client.put(f"/api/admin/rights/novels/{novel.id}", json={
        "status": "licensed", "grantor": "NXB A", "expires_on": "2030-01-01", "evidence_url": "https://drive.google.com/x"})
    assert ok.status_code == 200 and ok.json()["enough"] is True
    detail = (await admin_client.get(f"/api/admin/rights/novels/{novel.id}")).json()
    assert detail["record"]["grantor"] == "NXB A" and detail["history"][0]["actor"] == "testadmin"


async def test_info_only_scope_caps_a_public_work(admin_client, db):
    novel = await add(db, "范围")
    await admin_client.put(f"/api/admin/rights/novels/{novel.id}", json={"status": "permission", "scope": "info_only"})
    await db.refresh(novel)
    assert novel.visibility == "info"


async def test_showing_full_text_without_rights_needs_an_override(admin_client, db):
    novel = await add(db, "显示", visibility="hidden")
    refused = await admin_client.post(f"/api/admin/rights/novels/{novel.id}/visibility", json={"visibility": "public"})
    assert refused.status_code == 409
    allowed = await admin_client.post(f"/api/admin/rights/novels/{novel.id}/visibility",
                                      json={"visibility": "public", "override": True})
    assert allowed.json()["visibility"] == "public"


async def test_bulk_status_marks_own_works(admin_client, db):
    first, second = await add(db, "自一"), await add(db, "自二")
    result = (await admin_client.post("/api/admin/rights/bulk-status", json={
        "novel_ids": [first.id, second.id], "status": "original"})).json()
    assert result["changed"] == 2
    preview = (await admin_client.post("/api/admin/rights/takedown/preview", json={})).json()
    assert preview["novel_count"] == 0


async def test_csv_export_neutralises_formulas(admin_client, db):
    await add(db, "=HYPERLINK(1)", title_vi="=cmd")
    response = await admin_client.get("/api/admin/rights/export.csv")
    assert response.status_code == 200 and "text/csv" in response.headers["content-type"]
    assert "'=cmd" in response.text and ",=cmd" not in response.text


# --- expiry --------------------------------------------------------------------------------------------------------

async def test_expired_licence_switches_to_its_expiry_mode(db):
    novel = await add(db, "过期", rights_status="licensed")
    db.add(NovelRights(novel_id=novel.id, expires_on=datetime.date(2026, 1, 1), on_expiry="info"))
    await db.commit()
    assert await rights.apply_expiries(db, on_day=datetime.date(2026, 1, 1)) == []
    assert await rights.apply_expiries(db, on_day=datetime.date(2026, 1, 2)) == [novel.id]
    await db.refresh(novel)
    assert (novel.rights_status, novel.visibility) == ("expired", "info")


async def test_takedown_counts_a_lapsed_licence_before_the_expiry_check(db):
    novel = await add(db, "已过", rights_status="permission")
    db.add(NovelRights(novel_id=novel.id, expires_on=rights.today() - datetime.timedelta(days=1)))
    await db.commit()
    preview = await rights.preview_takedown(db, ["expired"], "hidden")
    assert preview["novel_count"] == 1


async def test_expiry_gate_runs_at_most_once_per_interval(db):
    novel = await add(db, "闸", rights_status="licensed")
    db.add(NovelRights(novel_id=novel.id, expires_on=rights.today() - datetime.timedelta(days=3)))
    await db.commit()
    from app.database import AsyncSessionLocal
    gate = rights.ExpiryGate(every=600)
    await gate.run(AsyncSessionLocal)
    assert not gate.due()
    await db.refresh(novel)
    assert (novel.rights_status, novel.visibility) == ("expired", "hidden")


def test_expiry_gate_is_due_right_after_boot(monkeypatch):
    # A fresh machine's monotonic clock can read less than the interval; the first check must still run.
    monkeypatch.setattr(rights.time, "monotonic", lambda: 5.0)
    assert rights.ExpiryGate(every=600).due()


async def test_overview_warns_about_licences_ending_soon(admin_client, db):
    novel = await add(db, "将到", rights_status="licensed")
    db.add(NovelRights(novel_id=novel.id, expires_on=rights.today() + datetime.timedelta(days=10)))
    await db.commit()
    overview = (await admin_client.get("/api/admin/rights/overview")).json()
    assert [item["id"] for item in overview["expiring"]] == [novel.id]


# --- translation and crawling stay away from removed works --------------------------------------------------------

async def test_translation_refuses_and_cancels_removed_works(admin_client, db):
    from app.translator.job_models import TranslationTask
    from app.translator.worker import TranslationManager
    novel = await add(db, "停译", translated=False)
    queued = await TranslationManager().start_translation(novel.id)
    assert queued["status"] == "started"
    await takedown(admin_client)
    statuses = (await db.scalars(select(TranslationTask.status).where(TranslationTask.novel_id == novel.id))).all()
    assert statuses and set(statuses) == {"cancelled"}
    with pytest.raises(ValueError):
        await TranslationManager().start_translation(novel.id)


async def test_batch_translation_skips_removed_works(db):
    from app.translator.batch_manager import BatchTranslationManager
    from app.translator.job_models import TranslationTask
    gone = await add(db, "批除", translated=False, visibility="hidden")
    kept = await add(db, "批留", translated=False)
    await BatchTranslationManager().start_batch(novel_ids=[gone.id, kept.id], policy="round_robin", chapters_per_novel=1)
    novels = set((await db.scalars(select(TranslationTask.novel_id))).all())
    assert novels == {kept.id}


async def test_dispatcher_drops_a_task_whose_work_was_removed(db):
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from app.translator import dispatcher
    from app.translator.jobs import acquire_lease
    from app.translator.job_models import TranslationTask
    from app.translator.worker import TranslationManager
    novel = await add(db, "派发", translated=False)
    await TranslationManager().start_translation(novel.id)
    novel.visibility = "hidden"  # removed directly, without stop_work: the worker must still refuse
    await db.commit()
    provider = SimpleNamespace(translate_chapter=AsyncMock(side_effect=AssertionError("must not translate")))
    await acquire_lease("unit-worker")
    await dispatcher.process_next("unit-worker", provider)
    provider.translate_chapter.assert_not_called()
    db.expire_all()
    assert set((await db.scalars(select(TranslationTask.status))).all()) == {"cancelled"}


async def test_sync_skips_removed_works(db, monkeypatch):
    from app.crawler.auto_updater import AutoUpdater
    novel = await add(db, "不爬", visibility="hidden")
    monkeypatch.setattr("app.crawler.auto_updater.get_crawler", lambda url: (_ for _ in ()).throw(AssertionError("crawled")))
    result = await AutoUpdater().sync_single_novel(novel.id)
    assert result["status"] == "skipped"


async def test_strict_mode_hides_new_imports(admin_client, db):
    assert await rights.initial_visibility(db) == "public"
    await admin_client.put("/api/admin/rights/policy", json={"strict": True})
    db.expire_all()
    assert await rights.initial_visibility(db) == "hidden"
    events = (await db.scalars(select(RightsEvent.action))).all()
    assert "policy" in events


# --- public claims ------------------------------------------------------------------------------------------------

def claim_body(novel_id, **fields):
    return {"page_url": f"https://tim-truyen.win/truyen/x-{novel_id}", "claimant_name": "Nguyễn Văn A",
            "claimant_email": "a@example.com", "relationship_to_work": "owner",
            "work_description": "Tôi là tác giả của truyện này, đăng chính thức tại ...", "good_faith": True, **fields}


async def test_claim_marks_the_work_disputed_and_accepting_hides_it(client, admin_client, db):
    novel = await add(db, "投诉")
    page = await client.get(f"/ban-quyen?url=/truyen/x-{novel.id}")
    assert page.status_code == 200 and f"/truyen/x-{novel.id}" in page.text
    sent = await client.post("/api/rights/claims", json=claim_body(novel.id))
    assert sent.status_code == 200 and sent.json()["matched"] is True
    await db.refresh(novel)
    assert (novel.rights_status, novel.visibility) == ("disputed", "public")  # a claim alone hides nothing
    claims = (await admin_client.get("/api/admin/rights/claims")).json()["items"]
    assert claims[0]["claimant_name"] == "Nguyễn Văn A"
    await admin_client.post(f"/api/admin/rights/claims/{claims[0]['id']}/resolve", json={"decision": "accept"})
    novel_id = novel.id
    db.expire_all()
    novel = await db.get(Novel, novel_id)
    assert (novel.rights_status, novel.visibility) == ("no_rights", "hidden")
    async with anonymous() as visitor:
        assert (await visitor.get(f"/truyen/x-{novel_id}")).status_code == 410


async def test_rejected_claim_clears_the_dispute(client, admin_client, db):
    novel = await add(db, "驳回")
    await client.post("/api/rights/claims", json=claim_body(novel.id))
    claim = await db.scalar(select(RightsClaim))
    novel_id = novel.id
    await admin_client.post(f"/api/admin/rights/claims/{claim.id}/resolve", json={"decision": "reject"})
    db.expire_all()
    assert (await db.get(Novel, novel_id)).rights_status == "unknown"


async def test_claim_form_rejects_bad_input_and_bots(client, db):
    novel = await add(db, "表单")
    assert (await client.post("/api/rights/claims", json=claim_body(novel.id, good_faith=False))).status_code == 400
    assert (await client.post("/api/rights/claims", json=claim_body(novel.id, claimant_email="nope@nowhere"))).status_code == 400
    assert (await client.post("/api/rights/claims", json=claim_body(novel.id, page_url="ftp://x/y"))).status_code == 400
    bot = await client.post("/api/rights/claims", json=claim_body(novel.id, website="spam"))
    assert bot.json()["id"] == 0
    assert await db.scalar(select(func.count(RightsClaim.id))) == 0


async def test_claim_form_is_rate_limited(client, db):
    novel = await add(db, "限速")
    codes = [(await client.post("/api/rights/claims", json=claim_body(novel.id))).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


# --- cache purge ------------------------------------------------------------------------------------------------

async def test_takedown_purges_the_cloudflare_cache_when_configured(admin_client, db, monkeypatch):
    from app import edge_purge
    calls = []

    def handler(request):
        calls.append((request.url.path, request.headers["authorization"]))
        return httpx.Response(200, json={"success": True})

    monkeypatch.setattr(config, "CLOUDFLARE_ZONE_ID", "zone123")
    monkeypatch.setattr(config, "CLOUDFLARE_API_TOKEN", "token456")
    monkeypatch.setattr(edge_purge, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await add(db, "清缓存")
    _, result = await takedown(admin_client)
    assert result["cache_purged"] is True
    assert calls == [("/client/v4/zones/zone123/purge_cache", "Bearer token456")]


async def test_purge_is_off_without_configuration():
    from app import edge_purge
    assert await edge_purge.purge_everything() is None


# --- static export and radar catalogue ---------------------------------------------------------------------------

async def test_static_export_plan_skips_removed_works(db):
    from scripts.export_static import plan
    public = await add(db, "静一")
    info = await add(db, "静二", visibility="info")
    hidden = await add(db, "静三", visibility="hidden")
    paths = [path async for path in plan(db, 1000)]
    assert any(p.endswith(f"-{public.id}/chuong-1") for p in paths)
    assert any(p.endswith(f"-{info.id}") for p in paths)
    assert not any(f"-{info.id}/chuong" in p for p in paths)
    assert not any(p.endswith(f"-{hidden.id}") or f"-{hidden.id}/" in p for p in paths)


# --- paths added with the Chinese data fix (PR #11) ----------------------------------------------

async def test_default_cover_does_not_name_a_hidden_work(db):
    hidden = await add(db, "封面隐", visibility="hidden")
    info = await add(db, "封面信", visibility="info")
    async with anonymous() as visitor:
        assert (await visitor.get(f"/covers/default/{hidden.id}.svg")).status_code == 404
        assert (await visitor.get(f"/covers/default/{info.id}.svg")).status_code == 200


def test_scheduled_sync_and_cover_fix_skip_taken_down_works():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "scripts"
    for name in ("scheduled_sync.py", "fix_covers.py"):
        assert 'Novel.visibility == "public"' in (root / name).read_text(encoding="utf-8"), name
