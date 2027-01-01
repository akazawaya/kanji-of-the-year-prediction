import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import parse_qs, urlsplit

import scrapy

from . import parsers, storage
from .config import ANNOUNCEMENTS, CATEGORY_URL, INDEX_URL, JST, NEWS_URL, RESULT_URL


def load_dates():
    with ANNOUNCEMENTS.open(encoding="utf-8") as file:
        dates = {}
        for row in csv.DictReader(file):
            day = date.fromisoformat(row["announced_on"])
            if (
                day.year in dates
                or row["source_type"] not in ("official", "press")
                or not row["source_url"]
            ):
                raise ValueError(f"発表日の設定を確認 {day}")
            dates[day.year] = (day, row["source_type"])
        return dates


@dataclass
class NewsPage:
    code: int
    page: int
    step: int
    next_url: str | None
    years: list[int] = field(default_factory=list)
    pending: dict[str, parsers.UndatedHeadline] = field(default_factory=dict)
    failed: bool = False


class Collector(scrapy.Spider):
    name = "kanji_of_the_year"
    allowed_domains = ("www.kanken.or.jp", "www.kanjipedia.jp", "news.livedoor.com")

    def __init__(self, options, db, **kwargs):
        super().__init__(**kwargs)
        self.options = options
        self.db = db
        self.dates = load_dates()
        self.pending = {}
        self.seen = set()
        self.listed = set()
        self.today = datetime.now(JST).date()
        self.failures = 0
        self.progress = (
            options.db.with_suffix(".progress")
            / f"{min(options.years)}-{max(options.years)}"
        )
        self.pages = 0
        self.retry_categories = set()
        self.saved = 0
        self.completed_years = set()
        self.known = {
            row[0]
            for row in db.execute("""SELECT kanji FROM kanji_characters k
            WHERE EXISTS(SELECT 1 FROM kanji_meanings m WHERE m.kanji_character_id=k.id)""")
        }

    def problem(self, message):
        self.failures += 1
        self.logger.error("%s", message)

    def failed(self, failure):
        self.problem(f"{failure.request.url} {failure.getErrorMessage()}")

    def request(self, url, callback, priority=0, **kwargs):
        return scrapy.Request(
            url,
            callback=callback,
            errback=self.failed,
            priority=priority,
            cb_kwargs=kwargs,
        )

    async def start(self):
        opt = self.options
        if opt.command in ("votes", "all"):
            provisional = [str(y) for y in opt.years if self.dates[y][1] == "press"]
            if opt.include_press and provisional:
                print(
                    f"発表日に報道資料の暫定値を使用する年 {', '.join(provisional)}",
                    flush=True,
                )
            for year in opt.years:
                yield self.request(
                    RESULT_URL.format(year=year), self.parse_votes, 10, year=year
                )
        if opt.command in ("kanji", "all"):
            yield self.request(INDEX_URL, self.parse_index)
        if opt.command in ("news", "all"):
            self.progress.mkdir(parents=True, exist_ok=True)
            if opt.url:
                for url in opt.url:
                    yield self.request(url, self.parse_detail)
            elif opt.category:
                for code in opt.category:
                    for request in self.start_category(code):
                        yield request
            else:
                yield self.request(NEWS_URL, self.parse_categories)

    def parse_votes(self, response, year):
        announced, source = self.dates[year]
        event, results = parsers.votes(response, year, announced)
        if source == "press" and not self.options.include_press:
            self.problem(
                f"{year}年は発表日の公式資料が未確認。登録保留（報道ベースの試行のみ --include-press）"
            )
            return
        self.pending[year] = (event, results)
        for char, (_, _, url) in results.items():
            yield from self.fetch_character(char, url, 10)
        self.flush_votes()

    def flush_votes(self):
        for year, (event, results) in list(self.pending.items()):
            if results.keys() <= self.known:
                storage.save_votes(self.db, event, results)
                del self.pending[year]
                self.completed_years.add(year)
                print(f"{year}年 公式順位 {len(results)}件 保存", flush=True)

    def parse_index(self, response):
        anchors = response.css('#soukakusuResultList a[href^="/kanji/"]')
        if not anchors and not re.search(
            r"<h3>三十[一二三四五六七八九]画</h3>", response.text
        ):
            raise ValueError(f"総画数索引の形式を確認 {response.url}")
        for link in anchors:
            if not parsers.DICTIONARY.fullmatch(link.attrib["href"]):
                continue
            char = parsers.content(link)
            if len(char) != 1:
                continue
            if self.options.characters:
                wanted = char in self.options.characters
            elif self.options.group == "joyo":
                wanted = bool(link.xpath('../@class[contains(.,"txtColorRed")]'))
            else:
                wanted = parsers.jis_level(char) in (1, 2)
            if wanted:
                self.listed.add(char)
                yield from self.fetch_character(
                    char, response.urljoin(link.attrib["href"])
                )
        if self.options.characters and set(self.options.characters) <= self.listed:
            return
        for link in response.css('a[href*="/sakuin/soukakusu/"]::attr(href)').getall():
            if parsers.INDEX.fullmatch(urlsplit(link).path):
                yield self.request(response.urljoin(link), self.parse_index, priority=1)

    def fetch_character(self, char, url, priority=0):
        if char in self.seen or (char in self.known and not self.options.refresh):
            return
        if urlsplit(url).hostname != "www.kanjipedia.jp":
            raise ValueError(f"辞書URLを確認 {url}")
        self.seen.add(char)
        yield self.request(url.rstrip("/"), self.parse_character, priority, char=char)

    def parse_character(self, response, char):
        data = parsers.character(response, char, self.today)
        storage.save_character(self.db, *data)
        if not data[1]:
            self.problem(f"{char} の意味を取得できない {response.url}")
        self.known.add(char)
        self.saved += 1
        if self.saved % 50 == 0:
            print(f"漢字 {self.saved}字 保存", flush=True)
        self.flush_votes()

    def parse_categories(self, response):
        codes = {code for code, _, _ in parsers.category_links(response)}
        if not codes:
            raise ValueError("カテゴリ一覧が見つからない")
        for code in sorted(codes):
            yield from self.start_category(code)

    def start_category(self, code):
        cursor = self.progress / f"{code}.txt"
        page = 1
        if cursor.exists() and not self.options.refresh:
            page = int(cursor.read_text())
        if page:
            yield self.news_request(code, page, 1)

    def news_request(self, code, page, step):
        url = CATEGORY_URL.format(code=code)
        if page > 1:
            url += f"?p={page}"
        return self.request(
            url, self.parse_news, priority=1 - step, code=code, page=page, step=step
        )

    def parse_news(self, response, code, page, step):
        next_url = response.css(
            'a[rel="next"]::attr(href), .pager .next a::attr(href)'
        ).get()
        batch = NewsPage(code, page, step, next_url)
        rows = []
        for item in parsers.headlines(response, code, datetime.now(JST)):
            if isinstance(item, parsers.UndatedHeadline):
                saved = self.db.execute(
                    "SELECT published_on FROM news_articles WHERE article_url=?",
                    (item.url,),
                ).fetchone()
                if saved:
                    batch.years.append(int(saved[0][:4]))
                else:
                    batch.pending[item.url] = item
            else:
                batch.years.append(int(item[1][:4]))
                if batch.years[-1] in self.options.years:
                    rows.append(item)
        if not batch.years and not batch.pending:
            raise ValueError(f"記事が0件 {response.url}")
        storage.save_news(self.db, rows)
        if batch.pending and step == 1:
            print(
                f"カテゴリ {code} p={page} 掲載日を記事ページで確認中（{len(batch.pending)}件）",
                flush=True,
            )
        return self.continue_news(batch)

    def parse_news_date(self, response, batch, item):
        try:
            day = parsers.detail_day(response)
        except ValueError as exc:
            batch.failed = True
            self.problem(f"{item.url} {exc}")
        else:
            year = int(day[:4])
            batch.years.append(year)
            if year in self.options.years:
                row = parsers.article(
                    item.title, day, item.url, item.category, datetime.now(JST)
                )
                storage.save_news(self.db, [row])
        return self.continue_news(batch)

    def failed_news_date(self, failure):
        batch = failure.request.cb_kwargs["batch"]
        batch.failed = True
        self.failed(failure)
        return self.continue_news(batch)

    def continue_news(self, batch):
        # A page is checkpointed only after all its detail lookups have finished.
        if batch.pending:
            url, item = batch.pending.popitem()
            yield scrapy.Request(
                url,
                self.parse_news_date,
                errback=self.failed_news_date,
                cb_kwargs={"batch": batch, "item": item},
                dont_filter=True,
                priority=1 - batch.step,
            )
            return

        code, page, step = batch.code, batch.page, batch.step
        years, next_url = batch.years, batch.next_url
        self.pages += 1
        if self.pages % 50 == 0:
            print(
                f"ニュース {self.pages}ページ確認 カテゴリ {code} p={page}", flush=True
            )
        next_page = 0
        if next_url and (batch.failed or max(years) >= min(self.options.years)):
            next_page = int(parse_qs(urlsplit(next_url).query)["p"][0])
            if next_page != page + 1:
                raise ValueError(f"ページ番号が不連続 カテゴリ {code} p={page}")
        elif years and min(years) > min(self.options.years):
            self.logger.warning(
                "カテゴリ %s の一覧は %s で終了。指定した開始年まで遡れない",
                code,
                min(years),
            )
        # Continue other pages, but resume at the first incomplete page next run.
        if code not in self.retry_categories:
            if batch.failed:
                self.retry_categories.add(code)
            cursor = self.progress / f"{code}.txt"
            temp = cursor.with_suffix(".tmp")
            temp.write_text(str(page if batch.failed else next_page))
            temp.replace(cursor)
        if next_page and (not self.options.max_pages or step < self.options.max_pages):
            yield self.news_request(code, next_page, step + 1)

    def parse_detail(self, response):
        row = parsers.detail(response, datetime.now(JST))
        if int(row[1][:4]) in self.options.years:
            storage.save_news(self.db, [row])
