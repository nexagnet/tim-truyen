"""Bounded reader-sync data.

Every reader account stores one JSON blob (favourites, reading history,
preferences). It used to accept anything, so one account could be filled with
megabytes. Everything arriving from a client, and everything already stored,
passes through `sanitize` so the blob has a fixed worst-case size.
"""
import json
from typing import Any

MAX_FAVORITES = 200
MAX_HISTORY = 300
MAX_PREFERENCES = 32
MAX_ITEM_BYTES = 1024
MAX_ITEM_KEYS = 12
MAX_KEY_CHARS = 40
MAX_STRING_CHARS = 300
MAX_ID = 2_147_483_647
# Worst case is about 200 KiB + 300 KiB + 11 KiB of preferences; this is the backstop.
MAX_USER_DATA_BYTES = 600 * 1024


def _scalar(value: Any):
    """A JSON scalar clipped to a safe size, or `...` when it is not a scalar."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if isinstance(value, str):
        return value[:MAX_STRING_CHARS]
    return ...


def _flat(raw: Any, max_keys: int = MAX_ITEM_KEYS) -> dict:
    """A shallow dict of scalars. Nested values are dropped, not stored."""
    if not isinstance(raw, dict):
        return {}
    result = {}
    for key, value in raw.items():
        if len(result) >= max_keys:
            break
        if not isinstance(key, str) or not key or len(key) > MAX_KEY_CHARS:
            continue
        clean = _scalar(value)
        if clean is not ...:
            result[key] = clean
    return result


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode())


def _int(value: Any, low: int, high: int):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return None
    return value


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def sanitize_favorites(raw: Any) -> list:
    if not isinstance(raw, list):
        return []
    items = {}
    for entry in raw[:MAX_FAVORITES * 2]:
        item = _flat(entry)
        novel_id = _int(item.get("id"), 1, MAX_ID)
        if novel_id is None or _size(item) > MAX_ITEM_BYTES:
            continue
        item["id"] = novel_id
        items[novel_id] = item
    # Newest first, so the cap drops the oldest favourites.
    ordered = sorted(items.values(), key=lambda item: _text(item.get("savedAt")), reverse=True)
    return ordered[:MAX_FAVORITES]


def sanitize_history(raw: Any) -> dict:
    if not isinstance(raw, dict):
        return {}
    items = {}
    for key, entry in list(raw.items())[:MAX_HISTORY * 2]:
        if not isinstance(key, str) or not key.isascii() or not key.isdigit() or len(key) > 10:
            continue
        item = _flat(entry)
        index = _int(item.get("chapter_index", 0), 0, MAX_ID)
        if index is None or _size(item) > MAX_ITEM_BYTES:
            continue
        item["chapter_index"] = index
        items[key] = item
    newest = sorted(items, key=lambda key: _text(items[key].get("updated_at")), reverse=True)
    return {key: items[key] for key in newest[:MAX_HISTORY]}


def sanitize_preferences(raw: Any) -> dict:
    return _flat(raw, MAX_PREFERENCES)


def sanitize(raw: Any) -> dict:
    """The reader blob with fixed shape and bounded size. Never raises."""
    raw = raw if isinstance(raw, dict) else {}
    return {"favorites": sanitize_favorites(raw.get("favorites")),
            "reading_history": sanitize_history(raw.get("reading_history")),
            "preferences": sanitize_preferences(raw.get("preferences"))}


def merge(current: Any, incoming: Any) -> dict:
    """Merge a client's data into the stored data; both are sanitised first."""
    stored, sent = sanitize(current), sanitize(incoming)

    favorites = {item["id"]: item for item in stored["favorites"]}
    for item in sent["favorites"]:
        old = favorites.get(item["id"])
        if old is None or _text(item.get("savedAt")) >= _text(old.get("savedAt")):
            favorites[item["id"]] = item

    history = dict(stored["reading_history"])
    for key, item in sent["reading_history"].items():
        old = history.get(key)
        if old is None or item["chapter_index"] >= old["chapter_index"] \
                or _text(item.get("updated_at")) > _text(old.get("updated_at")):
            history[key] = item

    preferences = {**stored["preferences"], **sent["preferences"]}
    merged = sanitize({"favorites": list(favorites.values()), "reading_history": history,
                       "preferences": preferences})
    if _size(merged) > MAX_USER_DATA_BYTES:  # unreachable while the caps above hold
        raise ValueError("Dữ liệu đồng bộ quá lớn.")
    return merged
