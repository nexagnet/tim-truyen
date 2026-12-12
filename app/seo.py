"""Structured data (schema.org JSON-LD) for the public pages."""
import json


def script_safe(data) -> str:
    """JSON for an inline <script>: novel titles come from scraped pages, so '<', '>' and
    '&' are escaped (still valid JSON) to make '</script>' impossible."""
    return (json.dumps(data, ensure_ascii=False)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def book_jsonld(novel, base: str) -> dict:
    from app.urls import novel_path
    data = {
        "@context": "https://schema.org",
        "@type": "Book",
        "name": novel.title_vi or novel.title,
        "url": base + novel_path(novel),
        "inLanguage": "vi",
    }
    if novel.title_vi and novel.title:
        data["alternateName"] = novel.title
    if novel.author:
        data["author"] = {"@type": "Person", "name": novel.author}
    description = (getattr(novel, "description_vi", None) or novel.description or "").strip()
    if description:
        data["description"] = description[:500]
    cover = novel.cover_url or ""
    if cover.startswith("https://"):
        data["image"] = cover
    return data


def breadcrumb_jsonld(base: str, trail: list) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": base + path}
            for i, (name, path) in enumerate(trail, 1)
        ],
    }
