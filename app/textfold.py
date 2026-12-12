"""Accent-free, lower-case text for matching: "Phàm Nhân Tu Tiên" == "pham nhan tu tien"."""
import re
import unicodedata

_SPACES = re.compile(r"\s+")


def fold_text(value) -> str:
    text = unicodedata.normalize("NFD", (value or "").replace("đ", "d").replace("Đ", "D"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return _SPACES.sub(" ", text).strip()


def search_text(title_vi, title, author) -> str:
    """The one column a reader's query is matched against, without accents."""
    parts = [fold_text(title_vi), fold_text(title), fold_text(author)]
    return " | ".join(part for part in parts if part)[:1000]
