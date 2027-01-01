"""Run with uv run python -m scraping --help."""

import argparse
import logging
import sys
from contextlib import closing
from pathlib import Path

from scrapy.crawler import CrawlerProcess

from . import parsers, storage
from .config import DEFAULT_DB, JIS_SIZE, JOYO_SIZE, SETTINGS, YEARS
from .spider import Collector, load_dates


def years(value):
    try:
        parts = value.split("-")
        start, end = int(parts[0]), int(parts[-1])
        if len(parts) > 2 or start > end or start not in YEARS or end not in YEARS:
            raise ValueError
        return range(start, end + 1)
    except ValueError:
        raise argparse.ArgumentTypeError(
            "対象年は2005〜2026の単年または範囲（例 2024-2026）"
        ) from None


def options(argv=None):
    parser = argparse.ArgumentParser(
        prog="uv run python -m scraping",
        description="ニュース・漢字・投票結果をSQLiteに保存する",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""実行例
  uv run python -m scraping votes --years 2025
  uv run python -m scraping kanji --group joyo
  uv run python -m scraping news --category 533 --years 2012 --max-pages 2
  uv run python -m scraping all --include-press
  uv run python -m scraping report --years 2025

同じDBと対象年で再実行すると、保存済みの漢字と確認済みの記事一覧をスキップする。
投票結果は上位20字の辞書を取得してから年単位で登録する。
発表日は scraping/announcements.csv を参照し、既定では公式資料を確認した年のみ登録する。
all と report は予測用ニュース、評価用順位表、日別記事件数を年別のCSVに出力する。
取得エラー・未確認の年があるときは終了コード1を返す。""",
    )
    parser.add_argument(
        "command",
        choices=("all", "votes", "kanji", "news", "report"),
        help="all は3種を取得。report は年別CSVを出力",
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLiteファイル")
    parser.add_argument(
        "--years", type=years, default=YEARS, help="2005-2026（既定）、または単年"
    )
    parser.add_argument(
        "--include-press", action="store_true", help="発表日が報道資料の年も暫定登録"
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="取得済み漢字を更新し、記事一覧を先頭から再走査",
    )
    parser.add_argument(
        "--group",
        choices=("joyo", "jis"),
        default="joyo",
        help="常用漢字またはJIS第1・第2水準",
    )
    parser.add_argument("--characters", help="索引で指定した字だけを取得（例 虎水）")
    parser.add_argument(
        "--category", type=int, nargs="+", help="記事のカテゴリ番号（例 4 533）"
    )
    parser.add_argument(
        "--max-pages", type=int, help="カテゴリごとの確認ページ数を制限"
    )
    parser.add_argument(
        "--url", nargs="+", type=parsers.article_url, help="一覧の代わりに記事URLを指定"
    )
    args = parser.parse_args(argv)
    if args.max_pages is not None and args.max_pages < 1:
        parser.error("--max-pages は1以上")
    if args.url and (args.max_pages or args.category):
        parser.error("--url とカテゴリ指定・ページ数制限は併用不可")
    if args.command not in ("news", "all") and (
        args.url or args.category or args.max_pages
    ):
        parser.error("記事の指定には news または all を使用")
    if args.command not in ("kanji", "all") and args.characters:
        parser.error("漢字の指定には kanji または all を使用")
    return args


def crawl(opt, db):
    process = CrawlerProcess(SETTINGS)
    log = logging.FileHandler(opt.db.with_suffix(".log"), encoding="utf-8")
    log.setLevel(logging.WARNING)
    log.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger = logging.getLogger()
    logger.addHandler(log)
    crawler = process.create_crawler(Collector)
    request = process.crawl(crawler, options=opt, db=db)
    request.addErrback(lambda f: print(f.getTraceback(), file=sys.stderr))
    try:
        process.start()
    finally:
        logger.removeHandler(log)
        log.close()
    spider = crawler.spider
    if (
        not spider
        or not crawler.stats
        or crawler.stats.get_value("finish_reason") != "finished"
    ):
        print("収集中断。保存済みデータは再利用できる。", file=sys.stderr)
        return 1
    for year, (_, results) in spider.pending.items():
        spider.problem(
            f"{year}年 登録保留。未取得の漢字 {''.join(sorted(results.keys() - spider.known))}"
        )
    if opt.command in ("votes", "all"):
        missing_years = set(opt.years) - spider.completed_years
        if missing_years:
            spider.problem(f"今回登録できなかった年 {sorted(missing_years)}")
    if opt.command in ("all", "kanji"):
        if opt.characters:
            missing = set(opt.characters) - spider.known
            if missing:
                spider.problem(f"未取得の漢字 {''.join(sorted(missing))}")
        else:
            expected = JOYO_SIZE if opt.group == "joyo" else JIS_SIZE
            count = len(spider.listed & spider.known)
            if count != expected:
                spider.problem(f"候補の取得数 {count}/{expected}。未照合の字あり")
    errors = sum(
        n
        for key, n in crawler.stats.get_stats().items()
        if key.startswith("spider_exceptions/")
    )
    return int(
        bool(errors or spider.failures or crawler.stats.get_value("log_count/ERROR"))
    )


def main(argv=None):
    opt = options(argv)
    if opt.command == "report" and not opt.db.is_file():
        sys.exit(f"DBが存在しない {opt.db}")
    print(f"DB {opt.db}", flush=True)
    status = 0
    with closing(storage.connect(opt.db)) as db:
        if opt.command != "report":
            status = crawl(opt, db)
        for table in (
            "news_articles",
            "kanji_characters",
            "kanji_meanings",
            "kanji_readings",
            "kanji_words",
            "voting_events",
            "kanji_results",
        ):
            print(table, db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        if opt.command in ("all", "report"):
            dates = load_dates()
            for year in opt.years:
                if dates[year][1] == "press" and not opt.include_press:
                    print(f"{year}年は暫定値のため出力を保留", file=sys.stderr)
                    status = 1
                    continue
                try:
                    storage.export_year(
                        db, year, opt.db.with_suffix(".reports") / str(year)
                    )
                except ValueError as e:
                    print(e, file=sys.stderr)
                    status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
