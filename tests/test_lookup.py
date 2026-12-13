"""Tìm truyện qua video: bảng dữ liệu, chuẩn hóa link video, xếp hạng link."""
import datetime
import json

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.database import engine
from app.lookup import store
from app.lookup.models import (
    LINK_KINDS, SolutionCandidate, VideoSolution, VnLink, VnSite, WorkName, utcnow,
)
from app.lookup.video_url import BadVideoURL, parse_video_url

pytestmark = pytest.mark.asyncio

YT = "dQw4w9WgXcQ"
TT = "7312345678901234567"


@pytest.mark.parametrize("text, platform, video_id, url", [
    (f"https://www.youtube.com/watch?v={YT}&t=42s", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"http://youtube.com/watch?feature=share&v={YT}", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"https://m.youtube.com/watch?v={YT}", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"https://youtu.be/{YT}?si=abc", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"https://www.youtube.com/shorts/{YT}", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"youtube.com/live/{YT}", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"https://music.youtube.com/watch?v={YT}", "youtube", YT, f"https://www.youtube.com/watch?v={YT}"),
    (f"https://www.tiktok.com/@kenh.review/video/{TT}?is_from_webapp=1", "tiktok", TT,
     f"https://www.tiktok.com/@kenh.review/video/{TT}"),
    (f"https://m.tiktok.com/v/{TT}.html", "tiktok", TT, f"https://www.tiktok.com/@/video/{TT}"),
    ("Xem video này nhé https://vt.tiktok.com/ZSabc123/ hay lắm", "tiktok", "s:ZSabc123", "https://vt.tiktok.com/ZSabc123/"),
    ("https://vm.tiktok.com/ZMxyz789/", "tiktok", "s:ZMxyz789", "https://vm.tiktok.com/ZMxyz789/"),
    ("https://www.tiktok.com/t/ZT8abcde/", "tiktok", "s:ZT8abcde", "https://www.tiktok.com/t/ZT8abcde/"),
])
async def test_parse_video_url_accepts_known_shapes(text, platform, video_id, url):
    ref = parse_video_url(text)
    assert (ref.platform, ref.video_id, ref.url) == (platform, video_id, url)
    assert ref.short == video_id.startswith("s:")


@pytest.mark.parametrize("text", [
    "", "   ", "không có link", "https://example.com/watch?v=" + YT,
    "https://youtube.com.evil.example/watch?v=" + YT,
    "https://user:pw@www.youtube.com/watch?v=" + YT,
    "https://www.youtube.com:8443/watch?v=" + YT,
    "https://www.youtube.com/watch?v=short",
    "https://www.youtube.com/channel/UC123",
    "https://www.tiktok.com/@kenh/video/123",
    "https://www.tiktok.com/@kenh",
    "https://vt.tiktok.com/../../etc/",
    "javascript:alert(1)//youtube.com/watch?v=" + YT,
    "x" * 2001,
    "mail me at me@youtube.com/watch?v=" + YT,
])
async def test_parse_video_url_rejects_everything_else(text):
    with pytest.raises(BadVideoURL):
        parse_video_url(text)


async def test_parse_video_url_allows_label_before_link():
    assert parse_video_url("Link:https://youtu.be/" + YT).video_id == YT
    assert parse_video_url("(https://youtu.be/" + YT + ")").video_id == YT




async def test_norm_folds_vietnamese_and_keeps_chinese():
    assert store.norm("  Phàm Nhân  Tu Tiên! ") == "pham nhan tu tien"
    assert store.norm("Đấu Phá Thương Khung") == "dau pha thuong khung"
    assert store.norm("《斗破苍穹》") == "斗破苍穹"
    assert store.norm(None) == ""


async def test_tables_exist():
    async with engine.connect() as connection:
        names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    assert {"lookup_works", "lookup_work_names", "lookup_video_solutions", "lookup_solution_candidates",
            "lookup_reader_choices", "lookup_requests", "lookup_vn_sites", "lookup_vn_links",
            "lookup_link_checks"} <= names


async def test_upsert_work_and_names_are_idempotent(db):
    work = await store.upsert_work(db, work_key="k1", title_hv="Phàm Nhân Tu Tiên", title_zh="凡人修仙传",
                                   chapters_origin=2446)
    again = await store.upsert_work(db, work_key="k1", title_vi="Phàm Nhân Tu Tiên", title_hv="")
    assert again.id == work.id and again.title_hv == "Phàm Nhân Tu Tiên" and again.chapters_origin == 2446
    first = await store.add_name(db, work.id, "character", "Hàn Lập")
    second = await store.add_name(db, work.id, "character", "hàn  lập", confirmed=True)
    assert first.id == second.id and second.confirmed
    assert await store.add_name(db, work.id, "character", "!!!") is None
    with pytest.raises(ValueError):
        await store.add_name(db, work.id, "nickname", "x")
    await db.commit()
    names = (await db.execute(select(WorkName))).scalars().all()
    assert len(names) == 1


async def test_one_solution_per_video(db):
    db.add(VideoSolution(platform="youtube", video_id=YT, url="https://www.youtube.com/watch?v=" + YT, status="not_found"))
    await db.commit()
    db.add(VideoSolution(platform="youtube", video_id=YT, url="https://www.youtube.com/watch?v=" + YT, status="solved"))
    with pytest.raises(IntegrityError):
        await db.commit()


async def _site(db, host, enabled=True, licensed=False, ads=1):
    site = VnSite(host=host, name=host, enabled=enabled, licensed=licensed, ads_level=ads)
    db.add(site)
    await db.flush()
    return site


async def test_public_links_hide_disabled_sites_and_dead_links_and_rank(db):
    work = await store.upsert_work(db, work_key="k2", title_hv="Kiếm Lai", chapters_origin=1000)
    now = utcnow()
    good = await _site(db, "truyen-a.vn")
    licensed = await _site(db, "banquyen.vn", licensed=True, ads=0)
    off = await _site(db, "tat.vn", enabled=False)
    db.add_all([
        VnLink(work_id=work.id, site_id=good.id, url="https://truyen-a.vn/kiem-lai", chapters=1000,
               state="full", kind="convert", last_ok_at=now),
        VnLink(work_id=work.id, site_id=good.id, url="https://truyen-a.vn/kiem-lai-2", chapters=300,
               kind="human", status="dead", last_ok_at=now),
        VnLink(work_id=work.id, site_id=licensed.id, url="https://banquyen.vn/kiem-lai", chapters=200,
               kind="licensed", last_ok_at=now, chapters_per_week=7),
        VnLink(work_id=work.id, site_id=off.id, url="https://tat.vn/kiem-lai", chapters=1000, last_ok_at=now),
    ])
    await db.commit()
    links = await store.public_links(db, work.id)
    assert [item["host"] for item in links] == ["banquyen.vn", "truyen-a.vn"]
    assert links[0]["licensed"] is True


async def test_link_score_orders_by_alive_then_completeness_then_speed():
    site = VnSite(host="a.vn", ads_level=1)
    now = utcnow()
    stale = now - datetime.timedelta(days=10)
    fresh_full = VnLink(chapters=1000, state="full", kind="convert", status="alive", last_ok_at=now)
    fresh_half = VnLink(chapters=500, kind="convert", status="alive", last_ok_at=now, chapters_per_week=3)
    stale_full = VnLink(chapters=1000, state="full", kind="convert", status="alive", last_ok_at=stale)
    scores = [store.link_score(link, site, 1000, now=now) for link in (fresh_full, fresh_half, stale_full)]
    assert scores[0] > scores[1] > scores[2]
    assert set(store.KIND_POINTS) == set(LINK_KINDS)


async def test_solution_view_for_solved_and_candidates(db):
    work = await store.upsert_work(db, work_key="k3", title_hv="Tiên Nghịch", author_hv="Nhĩ Căn")
    other = await store.upsert_work(db, work_key="k4", title_hv="Tiên Ngạo")
    solved = VideoSolution(platform="youtube", video_id=YT, url="u", status="solved", work_id=work.id,
                           confidence=0.95, evidence=json.dumps({"reasons": ["Mô tả ghi tên truyện", 5, ""]}))
    unsure = VideoSolution(platform="tiktok", video_id=TT, url="u", status="candidates")
    db.add_all([solved, unsure])
    await db.flush()
    db.add_all([SolutionCandidate(solution_id=unsure.id, work_id=other.id, rank=2, reason="Tên gần giống"),
                SolutionCandidate(solution_id=unsure.id, work_id=work.id, rank=1, reason="Trùng tên nhân vật")])
    await db.commit()
    view = await store.solution_view(db, await store.get_solution(db, "youtube", YT))
    assert view["work"]["title_hv"] == "Tiên Nghịch" and view["reasons"] == ["Mô tả ghi tên truyện"]
    view = await store.solution_view(db, await store.get_solution(db, "tiktok", TT))
    assert [item["title_hv"] for item in view["candidates"]] == ["Tiên Nghịch", "Tiên Ngạo"]
    assert view["work"] is None


@pytest.mark.parametrize("url, host", [
    ("https://www.truyen.vn/a", "truyen.vn"), ("https://m.truyen.vn/a", "m.truyen.vn"),
    ("http://truyen.vn/a", None), ("https://1.2.3.4/a", None), ("https://truyen.vn:8080/a", None),
    ("https://a:b@truyen.vn/", None), ("https://localhost/", None), ("không phải link", None),
])
async def test_https_host(url, host):
    assert store.https_host(url) == host


async def test_site_for_host_matches_parent_domain():
    sites = {"truyen.vn": "A", "doc.net": "B"}
    assert store.site_for_host(sites, "m.truyen.vn") == "A"
    assert store.site_for_host(sites, "truyen.vn") == "A"
    assert store.site_for_host(sites, "khac.vn") is None
    assert store.site_for_host(sites, "truyen.vn.evil.com") is None
