import csv
import sqlite3
from datetime import date, timedelta

from .config import SCHEMA

NEWS_SQL = """
INSERT INTO news_articles
(title, published_on, article_url, is_result_article, article_category_code,
 article_category, main_category, collected_at)
VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(article_url) DO NOTHING
"""
KANJI_SQL = """
INSERT INTO kanji_characters
(kanji,jis_level,is_joyo_kanji,is_kyoiku_kanji,kanken_grade,stroke_count,classified_on,dictionary_url)
VALUES (?,?,?,?,?,?,?,?)
ON CONFLICT(kanji) DO UPDATE SET
 jis_level=excluded.jis_level, is_joyo_kanji=excluded.is_joyo_kanji,
 is_kyoiku_kanji=excluded.is_kyoiku_kanji, kanken_grade=excluded.kanken_grade,
 stroke_count=excluded.stroke_count, classified_on=excluded.classified_on,
 dictionary_url=excluded.dictionary_url RETURNING id
"""
EVENT_SQL = """
INSERT INTO voting_events(year,closed_on,announced_on,total_vote_count,source_url)
VALUES (?,?,?,?,?) ON CONFLICT(year) DO UPDATE SET
 closed_on=excluded.closed_on, announced_on=excluded.announced_on,
 total_vote_count=excluded.total_vote_count, source_url=excluded.source_url RETURNING id
"""
DETAILS = (
    ("kanji_meanings", "sense_no,meaning"),
    ("kanji_readings", "reading_type,reading"),
    ("kanji_words", "usage_type,word"),
)


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    return db


def save_character(db, info, meanings, readings, words):
    with db:
        key = db.execute(KANJI_SQL, info).fetchone()[0]
        for (table, columns), rows in zip(
            DETAILS, (list(enumerate(meanings, 1)), readings, words), strict=True
        ):
            if not rows:
                continue
            db.execute(f"DELETE FROM {table} WHERE kanji_character_id=?", (key,))
            db.executemany(
                f"INSERT INTO {table}(kanji_character_id,{columns}) VALUES(?,?,?)",
                [(key, *row) for row in rows],
            )


def save_votes(db, event, results):
    # Commit a complete year atomically, including corrections to earlier runs.
    with db:
        ids = dict(db.execute("SELECT kanji,id FROM kanji_characters"))
        missing = results.keys() - ids.keys()
        if missing:
            raise ValueError(f"{event[0]}年の未登録字 {''.join(sorted(missing))}")
        key = db.execute(EVENT_SQL, event).fetchone()[0]
        db.execute("DELETE FROM kanji_results WHERE voting_event_id=?", (key,))
        db.executemany(
            """INSERT INTO kanji_results
                       (voting_event_id,kanji_character_id,rank,vote_count) VALUES (?,?,?,?)""",
            [(key, ids[c], rank, n) for c, (rank, n, _) in results.items()],
        )


def save_news(db, articles):
    with db:
        db.executemany(NEWS_SQL, articles)


def export_year(db, year, directory):
    directory.mkdir(parents=True, exist_ok=True)
    event = db.execute(
        "SELECT announced_on FROM voting_events WHERE year=?", (year,)
    ).fetchone()
    if not event:
        raise ValueError(f"{year}年の投票情報が未登録")
    for view, order in (
        ("prediction_news", "published_on, article_url"),
        ("evaluation_results", "rank, kanji"),
    ):
        rows = db.execute(
            f"SELECT * FROM {view} WHERE year=? ORDER BY {order}", (year,)
        )
        with (directory / f"{view}.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as file:
            writer = csv.writer(file)
            writer.writerow([col[0] for col in rows.description])
            writer.writerows(rows)
    start = date(year, 1, 1)
    end = date.fromisoformat(event[0])
    counts = dict(
        db.execute(
            """SELECT published_on,count(*) FROM news_articles
                   WHERE published_on >= ? AND published_on < ? GROUP BY published_on""",
            (start.isoformat(), end.isoformat()),
        )
    )
    with (directory / "coverage.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as file:
        writer = csv.writer(file)
        writer.writerow(["published_on", "article_count"])
        for i in range((end - start).days):
            day = (start + timedelta(days=i)).isoformat()
            writer.writerow([day, counts.get(day, 0)])
    print(
        f"{year}年 記事 {sum(counts.values())}件 / 取得0件の日 {(end - start).days - len(counts)}日"
    )
