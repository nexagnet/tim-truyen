from datetime import timedelta

import pytest

from app import links
from app.auth import utcnow
from app.models import NovelProposal
from app.proposals import add_proposals
from app.translator.job_models import WorkerLease


def test_judge_colours_by_age():
    now = utcnow()
    assert links.judge(None, now)["state"] == "Chưa nối"
    assert links.judge(now - timedelta(hours=2), now)["dot"] == "jade"
    assert links.judge(now - timedelta(hours=30), now)["dot"] == "amber"
    assert links.judge(now - timedelta(days=5), now)["dot"] == "red"
    assert links.age_text(timedelta(seconds=20)) == "vừa xong"
    assert links.age_text(timedelta(hours=3)) == "3 giờ trước"
    assert links.age_text(timedelta(days=4)) == "4 ngày trước"


@pytest.mark.asyncio
async def test_nothing_is_connected_on_a_fresh_database(db):
    by_name = {item["name"]: item for item in await links.link_status(db)}
    assert [by_name[n]["state"] for n in ("pc", "radar", "nie")] == ["Chưa nối"] * 3


@pytest.mark.asyncio
async def test_radar_call_is_recorded_even_when_it_adds_nothing(db):
    await add_proposals(db, [])
    radar = {item["name"]: item for item in await links.link_status(db)}["radar"]
    assert radar["level"] == "ok" and radar["age"] == "vừa xong"
    assert {item["name"]: item for item in await links.link_status(db)}["nie"]["state"] == "Chưa nối"


@pytest.mark.asyncio
async def test_an_old_proposal_row_still_shows_when_the_radar_last_called(db):
    db.add(NovelProposal(source_url="https://www.piaotia.com/bookinfo/1/1.html", title_zh="旧", origin="radar",
                         created_at=utcnow() - timedelta(days=5)))
    db.add(NovelProposal(source_url="https://www.piaotia.com/bookinfo/2/2.html", title_zh="新", origin="nie",
                         created_at=utcnow() - timedelta(hours=1)))
    await db.commit()
    by_name = {item["name"]: item for item in await links.link_status(db)}
    assert by_name["radar"]["level"] == "dead" and by_name["nie"]["level"] == "ok"


@pytest.mark.asyncio
async def test_pc_is_judged_by_the_worker_lease(db):
    now = utcnow()
    db.add(WorkerLease(id=1, owner="pc", expires_at=now + timedelta(seconds=60)))
    await db.commit()
    assert {i["name"]: i for i in await links.link_status(db)}["pc"]["state"] == "Đang chạy"
    lease = await db.get(WorkerLease, 1)
    lease.expires_at = now - timedelta(hours=100)
    await db.commit()
    pc = {i["name"]: i for i in await links.link_status(db)}["pc"]
    assert pc["level"] == "dead" and "ngày" in pc["age"]


@pytest.mark.asyncio
async def test_admin_pages_show_the_status_strip(admin_client):
    for path in ("/admin", "/admin/proposals"):
        page = await admin_client.get(path)
        assert page.status_code == 200 and 'data-link="radar"' in page.text and "Chưa nối" in page.text
