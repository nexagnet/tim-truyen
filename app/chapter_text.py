"""Small, pure helpers that clean chapter text for display and for the crawler."""
import re

# A share-button line the source site prints inside the chapter body, e.g. "分享到Facebook脸书".
# Only short lines count, so a sentence that merely mentions a site is never removed.
AD_LINE = re.compile(
    r"^\W*(?:分享到\s*(?:Facebook|脸书|臉書|推特|Twitter|微博|微信|QQ)[\w\s脸书臉書推特]*"
    r"|(?:Facebook\s*脸书|Twitter\s*推特)"
    r"|Chia sẻ\s+(?:lên|tới|đến|qua|trên)\s+(?:Facebook|Twitter|Weibo|WeChat|QQ)[\w\s]*)\W*$", re.I)
MAX_AD_LENGTH = 40


def is_ad_line(line: str) -> bool:
    line = line.strip()
    return bool(line) and len(line) <= MAX_AD_LENGTH and bool(AD_LINE.match(line))


def strip_ad_lines(text: str) -> str:
    """Drop share/ad lines. Remaining non-empty lines are joined the way the crawler stores them."""
    return "\n\n".join(line.strip() for line in text.splitlines() if line.strip() and not is_ad_line(line))


def _plain(text: str) -> str:
    return re.sub(r"[\s\W_]+", " ", text.replace("#", " ").replace("*", " "), flags=re.UNICODE).strip().casefold()


def strip_leading_title(content: str, title: str) -> str:
    """The translator often starts the body with the chapter title, which the page already shows.

    Remove the first non-empty line when it is the same title; keep the text otherwise.
    """
    if not content or not title or not _plain(title):
        return content or ""
    lines = content.splitlines()
    for position, line in enumerate(lines):
        if not line.strip():
            continue
        if _plain(line) != _plain(title):
            return content
        rest = "\n".join(lines[position + 1:]).lstrip("\n")
        return rest if rest.strip() else content
    return content


def chapter_body(chapter) -> str:
    """Translated text ready for reading or export, without the repeated heading or ad lines."""
    return strip_leading_title(strip_ad_lines(chapter.content_vi or ""), chapter.chapter_title_vi or "")
