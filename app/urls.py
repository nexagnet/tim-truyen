"""Public page addresses: /truyen/{slug}-{id}[/chuong-{n}].

The numeric id is the key; the slug is only there for readers and search engines, so a
renamed novel keeps working and is redirected to its current address.
"""
import re
import unicodedata

MAX_SLUG = 60
MAX_ID = 2**63 - 1
_REF = re.compile(r"(?:^|-)(\d+)$")


def slugify(title) -> str:
    """ASCII, lower-case, dash separated. Titles with no Latin letters give ''."""
    text = unicodedata.normalize("NFKD", (title or "").replace("đ", "d").replace("Đ", "D"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return slug[:MAX_SLUG].strip("-")


def novel_slug(novel) -> str:
    return slugify(novel.title_vi or novel.title) or "truyen"


def novel_path(novel) -> str:
    return f"/truyen/{novel_slug(novel)}-{novel.id}"


def chapter_path(novel, chapter_index: int) -> str:
    return f"{novel_path(novel)}/chuong-{int(chapter_index)}"


def parse_novel_ref(ref: str):
    """The id at the end of '{slug}-{id}' (or a bare id); None when there is none."""
    match = _REF.search(ref or "")
    if not match:
        return None
    value = int(match.group(1))
    return value if 0 < value <= MAX_ID else None
