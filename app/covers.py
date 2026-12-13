"""Default cover for a novel whose source has none: an SVG with the title on it.

Served from /covers/default/{novel_id}.svg (app/routes/public.py) and stored in
Novel.cover_url as that relative path by scripts/fix_covers.py, so every template
that already shows cover_url shows it without change. Titles come from the source
and are escaped; the SVG carries no script, link or external reference.
"""
from __future__ import annotations

import hashlib
import unicodedata
from xml.sax.saxutils import escape

DEFAULT_COVER_PREFIX = "/covers/default/"
WIDTH, HEIGHT = 300, 400
# Dark backgrounds that keep white text readable; picked by a stable hash of the id.
PALETTE = (("#064e3b", "#022c22"), ("#1e3a8a", "#0f172a"), ("#7c2d12", "#1c1917"),
           ("#581c87", "#1e1b4b"), ("#134e4a", "#042f2e"), ("#7f1d1d", "#1c1917"))


def default_cover_url(novel_id: int) -> str:
    return f"{DEFAULT_COVER_PREFIX}{int(novel_id)}.svg"


def is_default_cover(url: str | None) -> bool:
    return bool(url) and url.startswith(DEFAULT_COVER_PREFIX)


def _width(char: str) -> int:
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def wrap_title(title: str, max_units: int = 14, max_lines: int = 5) -> list[str]:
    """Wrap by display width: CJK is two units, Latin one; Vietnamese breaks at spaces."""
    lines, line, units = [], "", 0
    for token in _tokens(" ".join((title or "").split())):
        size = sum(_width(c) for c in token)
        if line and units + size > max_units:
            lines.append(line.rstrip())
            line, units = "", 0
            token = token.lstrip()
            size = sum(_width(c) for c in token)
        line += token
        units += size
    if line.strip():
        lines.append(line.rstrip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines or ["Truyện"]


def _tokens(text: str):
    word = ""
    for char in text:
        if _width(char) == 2:
            if word:
                yield word
                word = ""
            yield char
        elif char == " ":
            yield word + " "
            word = ""
        else:
            word += char
    if word:
        yield word


def default_cover_svg(novel_id: int, title: str, subtitle: str | None = None) -> str:
    top, bottom = PALETTE[int(hashlib.sha1(str(novel_id).encode()).hexdigest(), 16) % len(PALETTE)]
    lines = wrap_title(title)
    size = 30 if len(lines) <= 3 else 24
    start = HEIGHT / 2 - (len(lines) - 1) * size * 0.65
    text = "".join(
        f'<text x="150" y="{start + i * size * 1.3:.0f}" font-size="{size}" font-weight="800" '
        f'text-anchor="middle" fill="#f8fafc">{escape(line)}</text>' for i, line in enumerate(lines))
    if subtitle:
        text += (f'<text x="150" y="{HEIGHT - 70}" font-size="15" text-anchor="middle" fill="#cbd5e1">'
                 f'{escape(wrap_title(subtitle, 26, 1)[0])}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" '
            f'role="img" aria-label="{escape(title or "Truyện", {chr(34): "&quot;"})}">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs>'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#g)"/>'
            f'<rect x="14" y="14" width="{WIDTH - 28}" height="{HEIGHT - 28}" fill="none" stroke="#f8fafc" stroke-opacity=".25"/>'
            f'<g font-family="Be Vietnam Pro, Noto Sans SC, sans-serif">{text}'
            f'<text x="150" y="{HEIGHT - 36}" font-size="13" text-anchor="middle" fill="#94a3b8">Truyện Dịch Việt</text></g></svg>')
