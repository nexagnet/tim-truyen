"""Genre catalogue and library ordering shared by the reader pages.

The source exposes nine ranking sections (``booksort1``..``booksort9``); the
code a novel was discovered under is the only reliable genre signal, because
the per-novel info page leaves its own category field blank.
"""
import datetime

from sqlalchemy import desc, func, nullslast, or_, select

from app.models import Novel, NovelDailyView
from app.textfold import fold_text

# (slug, source booksort code, source label, Vietnamese label)
GENRES = (
    ("huyen-huyen", "1", "玄幻魔法", "Huyền huyễn ma pháp"),
    ("vo-hiep", "2", "武侠修真", "Võ hiệp tu chân"),
    ("do-thi", "3", "都市言情", "Đô thị ngôn tình"),
    ("lich-su", "4", "历史军事", "Lịch sử quân sự"),
    ("vong-du", "5", "网游竞技", "Võng du cạnh kỹ"),
    ("khoa-huyen", "6", "科幻小说", "Khoa huyễn"),
    ("kinh-di", "7", "恐怖灵异", "Kinh dị linh dị"),
    ("dong-nhan", "8", "同人漫画", "Đồng nhân mạn họa"),
    ("khac", "9", "其他类型", "Thể loại khác"),
)

BY_SLUG = {slug: {"slug": slug, "code": code, "source_label": source, "name": name}
           for slug, code, source, name in GENRES}
BY_CODE = {code: BY_SLUG[slug] for slug, code, _, _ in GENRES}

LIKE_ESCAPE = "\\"

STATUS_LABELS = {"ongoing": "Đang ra", "completed": "Hoàn thành"}


def genre_name(slug):
    entry = BY_SLUG.get(slug or "")
    return entry["name"] if entry else "Chưa phân loại"


def slug_for_code(code):
    entry = BY_CODE.get(str(code))
    return entry["slug"] if entry else None


# Reader-facing orderings. Each is one explainable column, not a blended score:
# a chart the reader cannot explain is a chart they cannot trust.
VI_ORDERINGS = {
    "doc-nhieu": ("Đọc nhiều nhất", Novel.view_count),
    "yeu-thich": ("Được yêu thích", Novel.favorite_count),
    "yeu-cau": ("Được yêu cầu dịch", Novel.request_count),
    "da-dich": ("Dịch được nhiều nhất", Novel.translated_chapters),
    # Computed from other tables, so there is no single column: see ranked_query.
    "7-ngay": ("Đọc nhiều 7 ngày qua", None),
    "30-ngay": ("Đọc nhiều 30 ngày qua", None),
    "danh-gia": ("Đánh giá cao nhất", None),
}

# Orderings offered on a genre page (label, ORDER BY terms).
GENRE_SORTS = {
    "doc-nhieu": ("Đọc nhiều", (desc(Novel.view_count), desc(Novel.updated_at))),
    "moi-cap-nhat": ("Mới cập nhật", (desc(Novel.updated_at),)),
    "nhieu-chuong-dich": ("Nhiều chương dịch", (desc(Novel.translated_chapters), desc(Novel.updated_at))),
}

WINDOWS = {"7-ngay": 7, "30-ngay": 30}
# Bayesian average: a novel with one 5-star vote must not outrank one with fifty 4.8s.
PRIOR_STARS, PRIOR_WEIGHT = 3.5, 5

CN_ORDERINGS = {
    "de-cu": ("Tổng đề cử tại nguồn", Novel.source_recommends),
    "thang": ("Đề cử trong tháng", Novel.source_monthly_recommends),
    "cat-giu": ("Lượt cất giữ tại nguồn", Novel.source_favorites),
    "do-dai": ("Truyện dài nhất", Novel.source_word_count),
}


def ordering(board, key):
    table = CN_ORDERINGS if board == "trung" else VI_ORDERINGS
    default = "de-cu" if board == "trung" else "doc-nhieu"
    chosen = key if key in table else default
    label, column = table[chosen]
    return chosen, label, column


def window_views(days, today=None):
    """Readers per novel over the last `days` days (today included)."""
    since = (today or datetime.datetime.utcnow().date()) - datetime.timedelta(days=days - 1)
    return (select(NovelDailyView.novel_id.label("novel_id"), func.sum(NovelDailyView.views).label("total"))
            .where(NovelDailyView.day >= since).group_by(NovelDailyView.novel_id).subquery())


def ranked_query(board, key, today=None):
    """Rows with no measurement sort last instead of pretending to be zero."""
    chosen, label, column = ordering(board, key)
    if chosen in WINDOWS:
        views = window_views(WINDOWS[chosen], today)
        return chosen, label, (select(Novel).join(views, views.c.novel_id == Novel.id)
                               .order_by(desc(views.c.total), desc(Novel.updated_at), Novel.id))
    if chosen == "danh-gia":
        score = (Novel.rating_sum + PRIOR_STARS * PRIOR_WEIGHT) / (Novel.rating_count + PRIOR_WEIGHT)
        return chosen, label, (select(Novel).where(Novel.rating_count > 0)
                               .order_by(desc(score), desc(Novel.rating_count), Novel.id))
    query = select(Novel).order_by(nullslast(desc(column)), desc(Novel.updated_at), Novel.id)
    return chosen, label, query


def search_filter(term):
    """Match the Vietnamese title, the source title, or the author, with or without accents.

    LIKE wildcards are escaped: a reader searching "100%" means the characters,
    not "anything", and an unescaped _ silently matches any single character.
    """
    escaped = term
    for character in (LIKE_ESCAPE, "%", "_"):
        escaped = escaped.replace(character, LIKE_ESCAPE + character)
    pattern = f"%{escaped}%"
    folded = fold_text(term)
    for character in (LIKE_ESCAPE, "%", "_"):
        folded = folded.replace(character, LIKE_ESCAPE + character)
    return or_(Novel.title.ilike(pattern, escape=LIKE_ESCAPE),
               Novel.title_vi.ilike(pattern, escape=LIKE_ESCAPE),
               Novel.author.ilike(pattern, escape=LIKE_ESCAPE),
               # Accent-free match: "pham nhan" finds "Phàm Nhân Tu Tiên".
               Novel.search_text.like(f"%{folded}%", escape=LIKE_ESCAPE))
