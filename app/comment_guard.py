"""Pure helpers that keep reader comments clean: text hygiene, reserved names, link spam."""
import re
import unicodedata

MAX_LINKS = 1
# Control characters, zero-width characters and bidi overrides (they reorder or hide text).
_INVISIBLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁠-⁩﻿]")
# A full URL is matched whole, so "https://a.com/x" counts once, not as a scheme plus a domain.
_LINK = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:com|net|org|vn|ru|cn|xyz|top|club|site|online|info|me|io|co)\b", re.I)
RESERVED_WORDS = ("admin", "quantri", "moderator", "administrator", "ban quan tri")


def clean_text(value: str) -> str:
    return _INVISIBLE.sub("", value or "").strip()


def clean_name(value: str) -> str:
    return re.sub(r"\s+", " ", clean_text(value))


def fold(value: str) -> str:
    """Lower-case, accent-free form used to compare names."""
    text = unicodedata.normalize("NFKD", value.replace("đ", "d").replace("Đ", "D"))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "", text)


def is_reserved_name(name: str, admin_username: str = "") -> bool:
    """Names that would pass for the site's own staff."""
    folded = fold(name)
    if not folded:
        return False
    if any(word.replace(" ", "") in folded for word in RESERVED_WORDS) or folded == "mod":
        return True
    admin = fold(admin_username)
    return len(admin) >= 3 and admin in folded


def count_links(text: str) -> int:
    return len(_LINK.findall(text))


def too_many_links(text: str) -> bool:
    return count_links(text) > MAX_LINKS
