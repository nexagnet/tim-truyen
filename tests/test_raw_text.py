"""The Chinese original copied from the source site stays off public pages by default."""
import pytest

from app import config

pytestmark = pytest.mark.asyncio


def chapter_page(novel, index):
    return f"/truyen/truyen-thu-{novel.id}/chuong-{index}"


async def test_untranslated_chapter_shows_no_chinese_body(client, sample_novel):
    page = (await client.get(chapter_page(sample_novel, 2))).text
    assert "原文二" not in page
    assert "chưa có bản dịch" in page
    assert 'id="btnModeRaw"' not in page and 'id="viewModeRaw"' not in page


async def test_translated_chapter_shows_only_vietnamese(client, sample_novel):
    page = (await client.get(chapter_page(sample_novel, 1))).text
    assert "Nội dung tiếng Việt" in page
    assert ">原文<" not in page and "原文</p>" not in page
    assert 'id="btnModeBilingual"' not in page and 'id="viewModeBilingual"' not in page
    assert "bản dịch mượt mà" in page


async def test_untranslated_chapter_donation_text_does_not_praise_a_translation(client, sample_novel):
    page = (await client.get(chapter_page(sample_novel, 2))).text
    assert "bản dịch mượt mà" not in page


async def test_raw_download_is_refused_and_not_offered(client, sample_novel):
    response = await client.get(f"/api/novels/{sample_novel.id}/download?lang=raw&format=txt")
    assert response.status_code == 422
    assert 'value="raw"' not in (await client.get("/")).text
    assert 'value="raw"' not in (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text


async def test_operator_can_opt_back_in(client, sample_novel, monkeypatch):
    monkeypatch.setattr(config, "SHOW_RAW_TEXT", True)
    page = (await client.get(chapter_page(sample_novel, 2))).text
    assert "原文二" in page and 'id="btnModeRaw"' in page
    assert 'value="raw"' in (await client.get(f"/truyen/truyen-thu-{sample_novel.id}")).text


async def test_footer_no_longer_claims_non_commercial(client):
    assert "phi thương mại" not in (await client.get("/")).text
