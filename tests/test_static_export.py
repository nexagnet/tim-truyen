"""The static export renders public pages to files and never touches anything it did not create."""
import pytest

from scripts import export_static as export
from app.urls import chapter_path, novel_path


@pytest.mark.parametrize("url,expected", [
    ("/", "index.html"),
    ("/the-loai", "the-loai/index.html"),
    ("/truyen/a-1/chuong-2", "truyen/a-1/chuong-2/index.html"),
    ("/robots.txt", "robots.txt"),
    ("/sitemap/novel/3.xml", "sitemap/novel/3.xml"),
])
def test_file_for(tmp_path, url, expected):
    assert export.file_for(tmp_path, url) == tmp_path / expected


def test_file_for_rejects_traversal(tmp_path):
    with pytest.raises(ValueError):
        export.file_for(tmp_path, "/a/../../etc/passwd")


def test_prepare_refuses_a_directory_it_did_not_create(tmp_path):
    (tmp_path / "precious.txt").write_text("x")
    with pytest.raises(SystemExit):
        export.prepare(tmp_path)
    assert (tmp_path / "precious.txt").exists()


def test_prepare_replaces_its_own_previous_output(tmp_path):
    out = tmp_path / "dist"
    export.prepare(out)
    (out / "old.html").write_text("old")
    export.prepare(out)
    assert not (out / "old.html").exists() and (out / export.MARKER).exists()


@pytest.mark.asyncio
async def test_export_writes_translated_pages_only(tmp_path, sample_novel):
    report = await export.export_site(tmp_path / "dist", max_files=100, site_url="https://truyen.example.org")
    out = tmp_path / "dist"
    assert (out / "index.html").exists() and (out / "robots.txt").exists()
    assert export.file_for(out, novel_path(sample_novel)).exists()
    assert export.file_for(out, chapter_path(sample_novel, 1)).exists()
    assert not export.file_for(out, chapter_path(sample_novel, 2)).exists()  # not translated yet
    page = export.file_for(out, chapter_path(sample_novel, 1)).read_text(encoding="utf-8")
    assert "Nội dung tiếng Việt" in page and 'rel="canonical"' in page
    assert not report.truncated


@pytest.mark.asyncio
async def test_export_stops_at_the_file_budget(tmp_path, sample_novel):
    report = await export.export_site(tmp_path / "dist", max_files=3, include_static=False)
    assert report.written == 3 and report.truncated


@pytest.mark.asyncio
async def test_export_does_not_count_views(tmp_path, db, sample_novel):
    from app.models import Novel
    await export.export_site(tmp_path / "dist", max_files=100)
    await db.refresh(sample_novel)
    assert not (await db.get(Novel, sample_novel.id)).view_count
