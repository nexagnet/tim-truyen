import re
from abc import ABC, abstractmethod
from typing import Dict, List, Any
from urllib.parse import urlsplit, urlunsplit

from .security import fetch_html, same_source_url

class BaseCrawler(ABC):
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://www.piaotia.com/",
        }

    async def fetch_html(self, url: str) -> str:
        return await fetch_html(url, self.headers, getattr(self, "encoding", "utf-8"))

    @abstractmethod
    async def get_novel_info(self, url: str) -> Dict[str, Any]:
        """
        Extracts novel details: title, author, description, cover_url, catalog_url
        """
        pass

    @abstractmethod
    async def get_chapter_list(self, catalog_url: str) -> List[Dict[str, Any]]:
        """
        Extracts all chapters: [{"title": str, "url": str, "index": int}]
        """
        pass

    @abstractmethod
    async def get_chapter_content(self, chapter_url: str) -> Dict[str, str]:
        """
        Extracts chapter text: {"title": str, "content": str}
        """
        pass


# --- Chapters split over several pages -------------------------------------
#
# Some sources cut a long chapter into pages ("11291060.html", "11291060_2.html")
# and end page one with "(本章未完，请点击下一页继续)". Storing page one alone
# publishes half a chapter, so the crawler follows the pages and refuses to
# return a chapter it could not finish.

MAX_CHAPTER_PAGES = 10
_PAGE_FILE = re.compile(r"^(?P<stem>[^/_\-]+?)(?:[_\-](?P<page>\d{1,2}))?\.(?P<ext>html?|shtml)$", re.IGNORECASE)
_NEXT_PAGE_TEXT = ("下一页", "下页", "下一頁")


class ChapterIncomplete(ValueError):
    """A chapter continues on a page that could not be fetched or found."""


def page_parts(url: str):
    """(directory, stem, page number, extension) of a chapter page URL, or None."""
    path = urlsplit(url).path
    directory, _, name = path.rpartition("/")
    match = _PAGE_FILE.match(name)
    if not match:
        return None
    return directory + "/", match.group("stem"), int(match.group("page") or 1), match.group("ext")


def find_next_page(soup, page_url: str) -> str | None:
    """The link to the next page of the SAME chapter, if the page has one.

    Accepts only links in the same directory whose file name is this chapter's
    stem plus a higher page number. A "下一页" link to another stem is the next
    chapter, not more of this one, and is ignored.
    """
    parts = page_parts(page_url)
    if parts is None:
        return None
    directory, stem, page, _ = parts
    best = None
    for anchor in soup.find_all("a", href=True):
        try:
            candidate = same_source_url(page_url, anchor["href"])
        except ValueError:
            continue
        found = page_parts(candidate)
        if not found or found[0] != directory or found[1] != stem or found[2] <= page:
            continue
        text = anchor.get_text(" ", strip=True)
        rank = (0 if any(word in text for word in _NEXT_PAGE_TEXT) else 1, found[2])
        if best is None or rank < best[0]:
            best = (rank, candidate)
    return best[1] if best else None


def guess_next_page(page_url: str) -> str | None:
    """'.../123.html' -> '.../123_2.html'; '.../123_2.html' -> '.../123_3.html'."""
    parts = page_parts(page_url)
    if parts is None:
        return None
    directory, stem, page, ext = parts
    split = urlsplit(page_url)
    return urlunsplit((split.scheme, split.netloc, f"{directory}{stem}_{page + 1}.{ext}", "", ""))


def _drop_repeated_heading(text: str, title: str) -> str:
    lines = text.split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and title:
        head = re.sub(r"[（(]\s*\d+\s*/\s*\d+\s*[)）]|\s+", "", lines[first])
        if head and head == re.sub(r"\s+", "", title):
            lines = lines[first + 1:]
    return "\n".join(lines).strip()


async def fetch_paged_chapter(crawler, first_url: str, parse_page) -> dict:
    """Fetch every page of a chapter and return the cleaned, joined text.

    ``parse_page(html, url)`` returns ``(title, text, next_url)``. Raises
    :class:`ChapterIncomplete` instead of returning part of a chapter.
    """
    from .cleaner import clean_content, has_continue_hint
    url, title, texts, seen = first_url, "", [], set()
    for number in range(1, MAX_CHAPTER_PAGES + 1):
        seen.add(url)
        try:
            html = await crawler.fetch_html(url)
        except Exception as error:
            if number == 1:
                raise
            raise ChapterIncomplete(
                f"Chương có nhiều trang nhưng không tải được trang {number} ({type(error).__name__}); "
                "không lưu nửa chương.") from error
        try:
            page_title, text, next_url = parse_page(html, url)
        except ValueError as error:
            if number == 1:
                raise
            raise ChapterIncomplete(
                f"Không đọc được nội dung trang {number} của chương; không lưu nửa chương.") from error
        if number == 1:
            title = page_title
        else:
            text = _drop_repeated_heading(text, title)
        texts.append(text)
        if next_url is None and has_continue_hint(text):
            next_url = guess_next_page(url)
        if next_url is None or next_url in seen:
            break
        url = next_url
    else:
        raise ChapterIncomplete(f"Chương dài hơn {MAX_CHAPTER_PAGES} trang; dừng để tránh lặp vô hạn.")
    cleaned = clean_content("\n\n".join(texts))
    if cleaned.truncated:
        raise ChapterIncomplete("Chương bị cắt (còn dòng 'đọc tiếp trang sau' ở cuối); không lưu nửa chương.")
    if not cleaned.text.strip():
        raise ValueError("Không tìm thấy nội dung chương (content).")
    return {"title": title, "content": cleaned.text}
