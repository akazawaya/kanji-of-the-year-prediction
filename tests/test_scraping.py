import csv
import sqlite3
from datetime import date, datetime

import pytest
from scrapy.http import HtmlResponse

from scraping import parsers, storage
from scraping.__main__ import options
from scraping.config import JST, YEARS
from scraping.spider import Collector, load_dates

TODAY = date(2027, 1, 1)
NOW = datetime(2027, 1, 1, tzinfo=JST)
NEWS = "https://news.livedoor.com/article/detail/"
KANJI = "https://www.kanjipedia.jp/kanji/1"
CHARS = "一二三四五六七八九十百千万億兆京上下左右"
USO_PAGE = """
<div id="kanjiLeftSection">
  <p id="kanjiOyaji">噓</p>
  <div class="kanjiExplanationArea">
    <img alt="準1級"><p class="kanjiKakusu">画数：(15)</p>
  </div>
  <ul class="kanjiType"><li>
    <ul><li><img alt="異体字"></li></ul>
    <div class="kanjiSubArea"><p class="subKanji">嘘</p></div>
  </li></ul>
</div>
<div id="kanjiRightSection"><h4><img alt="意味"></h4><div><p>うそ。</p></div></div>
"""


def html(body, url=KANJI):
    return HtmlResponse(url, body=body.encode(), encoding="utf-8")


@pytest.fixture
def db(tmp_path):
    con = storage.connect(tmp_path / "sample.sqlite3")
    yield con
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()


def result_html(chars=CHARS):
    rows = "".join(
        f'<tr><th>{min(pos, 19)}位</th><td><a href="{KANJI}{pos}"><strong>{c}</strong></a></td>'
        f"<td>{max(21 - pos, 2)}票<br>（1％）</td></tr>"
        for pos, c in enumerate(chars, 1)
    )
    return html(
        f"""
    <p class="p-single__main__param__total">20票<span>/1,000票</span></p>
    <dl><dt>募集期間</dt><dd>2026年10月15日（木）9:00～12月9日（水）18:00まで</dd></dl>
    <table><tbody class="p-single__rank__table__body">{rows}</tbody></table>
    """,
        "https://www.kanken.or.jp/kotoshinokanji/former/2026.html",
    )


def test_votes_and_report(db, tmp_path):
    dates = load_dates()
    assert set(dates) == set(YEARS)
    event, results = parsers.votes(result_html(), 2026, dates[2026][0])
    assert event[1:4] == ("2026-12-09", "2026-12-14", 1000)
    with pytest.raises(ValueError):
        storage.save_votes(db, event, results)
    assert not db.execute("SELECT * FROM voting_events").fetchall()
    for c in CHARS:
        storage.save_character(
            db, (c, 1, True, True, "10級", 1, "2027-01-01", KANJI), [], [], []
        )
    for _ in range(2):
        storage.save_votes(db, event, results)
    assert db.execute("SELECT count(*) FROM kanji_results").fetchone() == (20,)
    assert db.execute(
        "SELECT count(*) FROM kanji_results WHERE rank=19"
    ).fetchone() == (2,)
    assert db.execute(
        "SELECT vote_pct FROM evaluation_results WHERE rank=1"
    ).fetchone() == (2.0,)
    rows = [
        parsers.article(title, day, NEWS + str(i), (None, None, None), NOW)
        for i, (day, title) in enumerate(
            [
                ("2026-12-13", "大会"),
                ("2026-12-14", "決定"),
                ("2026-12-12", "今年の漢字は何か"),
                ("2025-12-13", "前年"),
            ]
        )
    ]
    storage.save_news(db, rows * 2)
    assert db.execute("SELECT count(*) FROM news_articles").fetchone() == (4,)
    assert db.execute("SELECT title FROM prediction_news").fetchall() == [("大会",)]
    storage.export_year(db, 2026, tmp_path)
    with (tmp_path / "coverage.csv").open(encoding="utf-8-sig") as f:
        days = list(csv.DictReader(f))
    assert days[0]["article_count"] == "0"
    assert days[-1] == {"published_on": "2026-12-13", "article_count": "1"}


@pytest.mark.parametrize("chars", [CHARS[:-1], CHARS[:-1] + "一"])
def test_refuse_invalid_rankings(chars):
    with pytest.raises(ValueError):
        parsers.votes(result_html(chars), 2026, date(2026, 12, 14))


def test_dictionary_sections(db):
    body = """
    <div id="kanjiLeftSection"><p id="kanjiOyaji">楽</p>
      <div class="kanjiExplanationArea">
        <img alt="常用漢字"><img alt="教育漢字"><img alt="9級">
        <p class="kanjiKakusu">画数：(13)</p>
      </div>
      <ul id="onkunList">
        <li><img alt="音"><p class="onkunYomi">ガク・ラク <span><img alt="外">ゴウ</span></p></li>
        <li><img alt="訓"><p class="onkunYomi">たの<span>しい</span></p></li>
      </ul>
    </div>
    <div id="kanjiRightSection">
      <h4><img alt="意味"></h4><div><p><img alt="一">ガク ①音。②演奏。 <img alt="二">ラク 休む。</p></div>
      <h4><img alt="下つき"></h4><div><p>神楽(カグラ)・(シンガク) <img alt="二">哀楽(アイラク)</p></div>
      <p>参考情報 今年の漢字</p>
    </div>
    <dl id="additionalInformation"><dt>「楽」から始まる言葉</dt><dd><a>楽器(ガッキ)</a></dd></dl>
    """
    info, m, r, w = parsers.character(html(body), "楽", TODAY)
    assert info[:6] == ("楽", 1, True, True, "9級", 13)
    assert m == ["音。", "演奏。", "休む。"]
    assert len(r) == 4 and ("訓読み", "たのしい") in r
    assert set(w) == {("先頭", "楽器"), ("下つき", "神楽"), ("下つき", "哀楽")}
    for _ in range(2):
        storage.save_character(db, info, m, r, w)
    assert db.execute("SELECT count(*) FROM kanji_meanings").fetchone() == (3,)
    assert db.execute("SELECT count(*) FROM kanji_words").fetchone() == (3,)
    with pytest.raises(sqlite3.IntegrityError):
        storage.save_character(db, info, ["修正"], [("不明", "テスト")], [])
    assert db.execute("SELECT count(*) FROM kanji_meanings").fetchone() == (3,)
    with pytest.raises(ValueError):
        parsers.character(html(body.replace("9級", "")), "楽", TODAY)


def test_variant_preserves_ranking_and_character_attributes(db):
    for char in CHARS[1:]:
        storage.save_character(
            db,
            (char, 1, True, True, "10級", 1, TODAY.isoformat(), KANJI),
            ["意味"],
            [],
            [],
        )
    spider = Collector(options(["votes", "--years", "2026"]), db)
    (request,) = spider.parse_votes(result_html("嘘" + CHARS[1:]), 2026)
    page = html(USO_PAGE, request.url)
    request.callback(page, **request.cb_kwargs)
    assert not spider.pending
    assert db.execute(
        "SELECT kanji FROM evaluation_results WHERE rank=1"
    ).fetchone() == ("嘘",)
    assert db.execute(
        "SELECT jis_level,stroke_count,kanken_grade FROM kanji_characters WHERE kanji='嘘'"
    ).fetchone() == (1, 14, "準1級")
    assert parsers.character(page, "噓", TODAY)[0][:6] == (
        "噓",
        3,
        False,
        False,
        "準1級",
        15,
    )


@pytest.mark.parametrize(
    "body",
    [
        USO_PAGE.replace("異体字", "旧字"),
        USO_PAGE.replace("嘘", "他"),
        USO_PAGE.replace("噓", "他"),
    ],
)
def test_reject_unconfirmed_variant(body):
    with pytest.raises(ValueError, match="見出しが一致しない"):
        parsers.character(html(body), "嘘", TODAY)


def test_index_selection_and_url(db, tmp_path):
    opt = options(["kanji", "--db", str(tmp_path / "test.sqlite3")])
    spider = Collector(opt, db)
    page = html("""
    <dl id="soukakusuResultList"><dd><ul>
    <li class="txtColorRed"><a href="/kanji/123/">虎</a></li>
    <li><a href="/kanji/456/">猫</a></li>
    </ul></dd></dl><a href="/sakuin/soukakusu/8/2">2</a>""")
    requests = list(spider.parse_index(page))
    assert [r.url for r in requests] == [
        "https://www.kanjipedia.jp/kanji/123",
        "https://www.kanjipedia.jp/sakuin/soukakusu/8/2",
    ]
    assert parsers.jis_level("彁") == 2
    assert parsers.jis_level("𠮟") == 3
    assert parsers.article_url(NEWS + "1?utm_source=x&key=a#link") == NEWS + "1/?key=a"


def test_news_resume(db, tmp_path):
    opt = options(
        [
            "news",
            "--years",
            "2025",
            "--db",
            str(tmp_path / "test.sqlite3"),
            "--max-pages",
            "1",
        ]
    )
    spider = Collector(opt, db)
    spider.progress.mkdir(parents=True)
    page = html(
        """
    <ul><li><div class="parent"><a>国内</a></div>
    <ul><li><a href="/article/category/4/">社会</a></li></ul></li></ul>
    <ul class="articleList"><li><a href="/article/detail/42/">
    <div class="articleListBody"><h3 class="articleListTtl">記事</h3>
    <time class="articleListDate" datetime="2024-12-31T15:01:00+00:00"></time></div>
    </a></li></ul><a rel="next" href="./?p=2">次</a>
    """,
        "https://news.livedoor.com/article/category/4/",
    )
    assert list(spider.parse_news(page, 4, 1, 1)) == []
    assert next(spider.start_category(4)).url.endswith("/4/?p=2")
    assert db.execute(
        "SELECT published_on,article_category,main_category FROM news_articles"
    ).fetchone() == ("2025-01-01", "社会", "国内")


def listing(*dates):
    rows = []
    for i, when in enumerate(dates):
        time = (
            f'<time class="articleListDate" datetime="{when}"></time>'
            if when is not None
            else ""
        )
        rows.append(f"""<li><a href="/article/detail/{i}/">
            <div class="articleListBody"><h3 class="articleListTtl">記事{i}</h3>{time}</div>
        </a></li>""")
    return html(
        f"""<h1 class="mainTtl">最新の恋愛ニュース</h1>
        <ul class="articleList">{"".join(rows)}</ul><a rel="next" href="./?p=2">次へ</a>""",
        "https://news.livedoor.com/article/category/805/",
    )


@pytest.fixture
def news_spider(db, tmp_path):
    opt = options(["news", "--years", "2025", "--db", str(tmp_path / "test.sqlite3")])
    spider = Collector(opt, db)
    spider.progress.mkdir(parents=True)
    return spider


def test_missing_dates_resolved_before_next_page(news_spider, db):
    cursor = news_spider.progress / "805.txt"
    page = listing("2025-02-02", None, "", "invalid")
    pending = list(news_spider.parse_news(page, 805, 1, 1))
    assert db.execute("SELECT title FROM news_articles").fetchall() == [("記事0",)]
    dates = {
        NEWS
        + "1/": '<time itemprop="datePublished" content="2025-03-03 04:05:06"></time>',
        NEWS
        + "2/": '<time itemprop="datePublished" content=""></time><script type="application/ld+json">{"datePublished":"2024-12-31T15:00:00Z"}</script>',
        NEWS + "3/": '<meta property="article:published_time" content="2027-01-01">',
    }
    while dates:
        assert not cursor.exists()
        (request,) = pending
        detail = html(dates.pop(request.url), request.url)
        pending = list(request.callback(detail, **request.cb_kwargs))
    assert cursor.read_text() == "2"
    assert pending[0].url.endswith("/805/?p=2")
    assert db.execute(
        "SELECT title,published_on,article_category_code,article_category FROM news_articles ORDER BY title"
    ).fetchall() == [
        ("記事0", "2025-02-02", 805, "恋愛ニュース"),
        ("記事1", "2025-03-03", 805, "恋愛ニュース"),
        ("記事2", "2025-01-01", 805, "恋愛ニュース"),
    ]


@pytest.mark.parametrize("network_failure", [False, True])
def test_failed_detail_keeps_first_incomplete_cursor(news_spider, db, network_failure):
    from twisted.python.failure import Failure

    (request,) = news_spider.parse_news(listing(None, None), 805, 1, 1)
    if network_failure:
        failure = Failure(TimeoutError("timeout"))
        failure.request = request
        (follow,) = request.errback(failure)
    else:
        (follow,) = request.callback(
            html("<time>不明</time>", request.url), **request.cb_kwargs
        )
    assert follow.url != request.url
    response = html(
        '<time itemprop="datePublished" content="2025-04-01"></time>', follow.url
    )
    (next_page,) = follow.callback(response, **follow.cb_kwargs)
    assert next_page.url.endswith("/805/?p=2")
    assert news_spider.failures == 1
    assert db.execute("SELECT article_url FROM news_articles").fetchall() == [
        (follow.url,)
    ]
    list(
        news_spider.parse_news(
            html(
                '<ul class="articleList"><li><a href="/article/detail/9/"><div class="articleListBody"><h3 class="articleListTtl">次</h3><time datetime="2025-02-01"></time></div></a></li></ul>',
                next_page.url,
            ),
            805,
            2,
            2,
        )
    )
    assert next(news_spider.start_category(805)).url.endswith("/805/")
    (retry,) = news_spider.parse_news(listing(None, None), 805, 1, 1)
    assert retry.url == request.url and not retry.cb_kwargs["batch"].pending
