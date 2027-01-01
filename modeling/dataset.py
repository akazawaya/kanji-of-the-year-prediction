from dataclasses import dataclass
from datetime import date, timedelta

from scraping.config import JIS_SIZE, JOYO_SIZE

GROUPS = {
    "joyo": ("k.is_joyo_kanji = 1", JOYO_SIZE),
    "jis": ("k.jis_level IN (1, 2)", JIS_SIZE),
}
HEADLINES = """
SELECT n.published_on, n.title, n.article_url, n.article_category_code, n.article_category
FROM news_articles n
WHERE n.published_on BETWEEN ? AND ? AND n.is_result_article = 0
ORDER BY n.published_on, n.article_url
"""
RESULTS = "SELECT kanji,rank FROM evaluation_results WHERE year=? ORDER BY rank,kanji"


@dataclass(frozen=True)
class Period:
    year: int
    closed: date
    announced: date

    def end(self, cutoff):
        return self.closed if cutoff == "closed" else self.announced - timedelta(days=1)


def period(db, year):
    row = db.execute(
        "SELECT closed_on,announced_on FROM voting_events WHERE year=?", (year,)
    ).fetchone()
    if row is None:
        return None
    closed, announced = map(date.fromisoformat, row)
    if not date(year, 1, 1) <= closed < announced <= date(year, 12, 31):
        raise ValueError(f"{year}年の締切日・発表日が不正")
    return Period(year, closed, announced)


def candidates(db, group):
    # 収集中の部分集合には公式順位から先に取得した字が偏って含まれる。
    condition, expected = GROUPS[group]
    rows = db.execute(f"""
        SELECT k.kanji, m.meaning
        FROM kanji_characters k LEFT JOIN kanji_meanings m ON m.kanji_character_id=k.id
        WHERE {condition} ORDER BY k.kanji, m.sense_no
    """)
    meanings = {}
    for char, meaning in rows:
        parts = meanings.setdefault(char, [])
        if meaning and meaning.strip():
            parts.append(meaning.strip())
    missing = [char for char, parts in meanings.items() if not parts]
    if len(meanings) != expected or missing:
        raise ValueError(
            f"{group} の候補 {len(meanings)}/{expected}字、意味なし {len(missing)}字 "
            + "".join(missing[:20])
        )
    return {char: " ".join(parts) for char, parts in meanings.items()}


def headlines(db, year, end):
    return db.execute(HEADLINES, (f"{year}-01-01", end.isoformat())).fetchall()
