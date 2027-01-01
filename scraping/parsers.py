"""Extract only the relevant sections, excluding dictionary notes and reader comments."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import JST, RANKING_SIZE

NUMBERED_SENSE = re.compile(r"[①-⑳㉑-㉟㊱-㊿]")
DATE_PARTS = re.compile(r"(\d+)月(\d+)日")
GRADE = re.compile(r"(?:\d+/)?準?\d+級")
GROUP_ICON = re.compile(r"^[一二三四五六七八九十]$")
CATEGORY = re.compile(r"/article/category/(\d+)/?$")
DETAIL = re.compile(r"/(?:article|topics)/detail/\d+/?$")
INDEX = re.compile(r"/sakuin/soukakusu/\d+(?:/\d+)?/?$")
DICTIONARY = re.compile(r"/kanji/\d+/?$")
RESULT_ARTICLE = re.compile(
    r"今年の漢字|今年の一字|清水寺.{0,16}(?:漢字|揮毫)|漢字.{0,16}清水寺"
)
READING_TYPES = {"音": "音読み", "訓": "訓読み"}
# 漢字ペディアの異体字欄には画数がない。親字と配当級・常用・教育区分が
# 同じと確認した組だけ、異体字自身の画数を使う。https://kanji.sljfaq.org/k/u5618.html
VARIANT_STROKES = {("噓", "嘘"): 14}


def content(node):
    return " ".join(node.xpath("string(.)").get("").split())


def required(nodes, field):
    if not nodes:
        raise ValueError(f"{field} が見つからない")
    return nodes[0]


def number(text):
    match = re.search(r"\d[\d,]*", text)
    if not match:
        raise ValueError(f"数値を取得できない {text[:40]}")
    return int(match[0].replace(",", ""))


def votes(response, year, announced):
    period = required(
        response.xpath('//dt[contains(.,"募集期間")]/following-sibling::dd[1]'),
        "募集期間",
    )
    dates = DATE_PARTS.findall(unicodedata.normalize("NFKC", content(period)))
    if len(dates) < 2 or str(year) not in content(period):
        raise ValueError("募集期間が不明")
    closed = date(year, *map(int, dates[1]))
    total_text = content(
        required(response.css(".p-single__main__param__total"), "総応募数")
    )
    total = number(total_text.split("/", 1)[1])
    results = {}
    for row in response.css("tbody.p-single__rank__table__body tr"):
        rank = number(content(required(row.css("th"), "順位")))
        cell, count = row.css("td")
        char = content(required(cell.css("strong"), "漢字"))
        url = cell.css("a::attr(href)").get("")
        if (
            len(char) != 1
            or char in results
            or not DICTIONARY.fullmatch(urlsplit(url).path)
        ):
            raise ValueError(f"漢字または辞書リンクが不正 {char} {url}")
        results[char] = (rank, number(content(count)), response.urljoin(url))
    ranks = [rank for rank, _, _ in results.values()]
    counts = [count for _, count, _ in results.values()]
    if (
        len(results) != RANKING_SIZE
        or ranks[0] != 1
        or ranks != sorted(ranks)
        or counts != sorted(counts, reverse=True)
        or sum(counts) > total
        or closed > announced
        or announced.year != year
    ):
        raise ValueError(f"{year}年の順位表または日付が不正 ({len(results)}件)")
    return (
        year,
        closed.isoformat(),
        announced.isoformat(),
        total,
        response.url,
    ), results


def jis_level(char):
    try:
        pair = char.encode("euc_jis_2004")
    except UnicodeEncodeError:
        return 0
    if len(pair) == 3 and pair[0] == 0x8F:
        return 4
    if len(pair) != 2:
        return 0
    row, col = (n - 160 for n in pair)
    if 16 <= row <= 46 or row == 47 and col <= 51:
        return 1
    if 48 <= row <= 83 or row == 84 and col <= 6:
        return 2
    return 3


def word_text(text):
    return re.sub(r"[（(][^）)]*[）)]|[〈〉▲△]", "", text).strip()


def groups(paragraph):
    """Keep boundaries marked by images, including separate on-reading sections."""
    parts = []
    for node in paragraph.xpath(".//text()|.//img"):
        if isinstance(node.root, str):
            parts.append(node.get())
        else:
            alt = node.attrib.get("alt", "")
            if GROUP_ICON.match(alt):
                yield "".join(parts).strip()
                parts.clear()
            elif alt:
                parts.append(f"【{alt}】")
    yield "".join(parts).strip()


def senses(paragraph):
    for group in groups(paragraph):
        # Some groups prefix numbered definitions with the reading, e.g. ガク ①...
        group = re.sub(r"^[ァ-ヺー・]+\s*(?=①|\s)", "", group)
        for part in NUMBERED_SENSE.split(group):
            if part.strip():
                yield part.strip()


def character(response, expected, today):
    left = required(response.css("#kanjiLeftSection"), "親字")
    head = content(required(left.css("#kanjiOyaji"), "漢字"))
    if head == expected:
        strokes = number(content(required(left.css(".kanjiKakusu"), "総画数")))
    else:
        strokes = VARIANT_STROKES.get((head, expected))
        variants = (
            left.css(".kanjiType").xpath('./li[.//img/@alt="異体字"]').css(".subKanji")
        )
        if strokes is None or not any(content(v) == expected for v in variants):
            raise ValueError(f"見出しが一致しない {expected!r} / {head!r}")
    icons = left.css(".kanjiExplanationArea img::attr(alt)").getall()
    grade = next((i for i in icons if GRADE.fullmatch(i)), None)
    if not grade and "配当外" not in icons:
        raise ValueError(f"{expected} の配当級が未確認")
    info = (
        expected,
        jis_level(expected),
        "常用漢字" in icons,
        "教育漢字" in icons,
        grade,
        strokes,
        today.isoformat(),
        response.url,
    )
    readings = set()
    for li in left.css("#onkunList li"):
        kind = READING_TYPES[li.css("img::attr(alt)").get()]
        for p in li.css(".onkunYomi"):
            readings.update((kind, r) for r in re.split(r"[・、\s]+", content(p)) if r)

    def section(label):
        return response.xpath(
            f'//div[@id="kanjiRightSection"]//h4[img/@alt="{label}"]/following-sibling::div[1]//p'
        )

    meanings = [sense for p in section("意味") for sense in senses(p)]
    words = {
        ("下つき", word_text(w))
        for p in section("下つき")
        for group in groups(p)
        for w in group.split("・")
        if word_text(w)
    }
    for link in response.xpath(
        '//dl[@id="additionalInformation"]/dt[contains(.,"から始まる言葉")]/following-sibling::dd[1]//a'
    ):
        word = word_text(content(link))
        if word:
            words.add(("先頭", word))
    return info, meanings, sorted(readings), sorted(words)


def category_links(response):
    for link in response.css('a[href*="/article/category/"]'):
        match = CATEGORY.fullmatch(urlsplit(link.attrib["href"]).path)
        if match:
            parent = link.xpath(
                'ancestor::li[div[@class="parent"]][1]/div/a/text()'
            ).get()
            yield int(match[1]), content(link) or None, parent


def article_url(url):
    parts = urlsplit(url)
    if parts.hostname != "news.livedoor.com" or not DETAIL.fullmatch(parts.path):
        raise ValueError(f"記事URLの形式が不正 {url}")
    params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_")
    ]
    return urlunsplit(
        ("https", parts.hostname, parts.path.rstrip("/") + "/", urlencode(params), "")
    )


def publication_day(values):
    for value in values:
        if not value or not value.strip():
            continue
        try:
            dt = datetime.fromisoformat(value.strip())
        except ValueError:
            continue
        return dt.astimezone(JST).date() if dt.tzinfo else dt.date()
    return None


def article(title, when, url, category, now):
    if not title:
        raise ValueError("見出しが空")
    day = publication_day([when])
    if not day:
        raise ValueError(f"掲載日が不明 {url}")
    result = bool(RESULT_ARTICLE.search(re.sub(r"\s+", "", title)))
    return (
        title,
        day.isoformat(),
        article_url(url),
        result,
        *category,
        now.isoformat(timespec="seconds"),
    )


@dataclass(frozen=True)
class UndatedHeadline:
    title: str
    url: str
    category: tuple[int, str | None, str | None]


def headlines(response, code, now):
    name = main = None
    for n, category, group in category_links(response):
        if n == code and category:
            name, main = category, group
            break
    if not name:
        name = (
            response.css("h1.mainTtl::text").get("").removeprefix("最新の").strip()
            or None
        )
    items = response.css("ul.articleList > li")
    if not items:
        raise ValueError("記事一覧が見つからない")
    for li in items:
        if not li.css(".articleListBody"):
            continue
        title = content(required(li.css(".articleListTtl"), "見出し"))
        url = article_url(response.urljoin(li.css("a::attr(href)").get("")))
        day = publication_day(
            li.css("time::attr(datetime), time::attr(content)").getall()
        )
        if day is None:
            yield UndatedHeadline(title, url, (code, name, main))
        else:
            yield article(title, day.isoformat(), url, (code, name, main), now)


def detail_day(response):
    candidates = response.css(
        'time[itemprop="datePublished"]::attr(content), '
        'time[itemprop="datePublished"]::attr(datetime), '
        'time.articleDate::attr(datetime), meta[property="article:published_time"]::attr(content)'
    ).getall()
    candidates.extend(re.findall(r'"datePublished"\s*:\s*"([^"]+)"', response.text))
    day = publication_day(candidates)
    if not day:
        raise ValueError("記事ページにも掲載日がない")
    return day.isoformat()


def detail(response, now):
    title = content(
        required(
            response.css("h1[itemprop=headline],h1.articleTtl,h1.topicsTtl"), "見出し"
        )
    )
    when = detail_day(response)
    link = response.css(
        "h1.topicsTtl a::attr(href), link[rel=canonical]::attr(href)"
    ).getall()
    url = response.urljoin(
        next((u for u in link if "/article/detail/" in u), response.url)
    )
    code = name = main = None
    for a in response.css(".breadcrumbs a"):
        path = urlsplit(a.attrib.get("href", "")).path
        match = CATEGORY.fullmatch(path)
        if match:
            code, name = int(match[1]), content(a)
        elif "/topics/category/" in path:
            main = content(a)
    return article(title, when, url, (code, name, main), now)
