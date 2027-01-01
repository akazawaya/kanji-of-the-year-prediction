"""uv run --group modeling python -m modeling --years 2023-2025 --cutoff both"""

import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from scraping.config import DEFAULT_DB, JST, RANKING_SIZE, YEARS
from scraping.spider import load_dates

from . import dataset, inference

FINAL_YEAR = max(YEARS)
DEFAULT_YEAR = FINAL_YEAR - 1
OUTPUT = DEFAULT_DB.parent / "predictions"
CUTOFFS = ("closed", "announced")
SUMMARY = (
    "year",
    "cutoff",
    "end_on",
    "date_source",
    "status",
    "headlines",
    "missing_days",
    "first",
    "hit_at_1",
    "overlap_at_20",
    "outside_candidates",
)


def development_years(value):
    try:
        parts = value.split("-")
        first, last = int(parts[0]), int(parts[-1])
        if len(parts) > 2 or not min(YEARS) <= first <= last < FINAL_YEAR:
            raise ValueError
        return range(first, last + 1)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"試行期間は{min(YEARS)}〜{DEFAULT_YEAR}年。{FINAL_YEAR}年は --final 専用"
        ) from None


def options(argv=None):
    parser = argparse.ArgumentParser(
        prog="uv run --group modeling python -m modeling",
        description="SBERTでニュース見出しと漢字の意味を比較し、上位20字を予測する。",
        epilog="例  uv run --group modeling python -m modeling --years 2023-2025 --cutoff both",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--years", type=development_years, help=f"単年または範囲（既定 {DEFAULT_YEAR}）"
    )
    selection.add_argument(
        "--final", action="store_true", help=f"最終評価の{FINAL_YEAR}年のみ実行"
    )
    parser.add_argument(
        "--cutoff",
        choices=(*CUTOFFS, "both"),
        default="announced",
        help="announced は発表前日、closed は募集締切日、both は両方",
    )
    parser.add_argument("--group", choices=dataset.GROUPS, default="joyo")
    parser.add_argument(
        "--include-press", action="store_true", help="発表日が報道ベースの年も含める"
    )
    parser.add_argument(
        "--db", type=Path, default=DEFAULT_DB, help="読取専用の入力SQLite"
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="出力先の新規ディレクトリ（既定 data/predictions/実行日時）",
    )
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--device", default="cpu", help="cpu、mps、cuda など")
    parser.add_argument(
        "--offline", action="store_true", help="ダウンロード済みモデルだけを使う"
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        parser.error("--batch-size は1以上")
    if args.final and args.cutoff == "both":
        parser.error("最終評価では事前に決めた締切条件を1つ指定する")
    args.years = [FINAL_YEAR] if args.final else list(args.years or [DEFAULT_YEAR])
    args.cutoffs = CUTOFFS if args.cutoff == "both" else (args.cutoff,)
    args.output = args.output or OUTPUT / datetime.now(JST).strftime("%Y%m%d-%H%M%S-%f")
    return args


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(fields)
        writer.writerows(rows)


def load_model(opt):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(
        inference.MODEL,
        revision=inference.REVISION,
        device=opt.device,
        local_files_only=opt.offline,
    )


def save_inputs(folder, rows, ends):
    write_csv(
        folder / "headlines.csv",
        (
            "published_on",
            "title",
            "article_url",
            "article_category_code",
            "article_category",
        ),
        rows,
    )
    counts = Counter(
        (key, day[:7], code, category)
        for key, end in ends.items()
        for day, _, _, code, category in rows
        if day <= end.isoformat()
    )
    write_csv(
        folder / "coverage.csv",
        ("cutoff", "month", "article_category_code", "article_category", "count"),
        ((*key, n) for key, n in counts.items()),
    )


def save_result(folder, predictions, official):
    write_csv(
        folder / "top20.csv",
        ("rank", "kanji", "mean_cosine", "score"),
        ((p.rank, p.kanji, p.mean_cosine, p.score) for p in predictions[:RANKING_SIZE]),
    )
    metrics, comparison = inference.evaluate(predictions, official)
    write_csv(
        folder / "comparison.csv",
        ("kanji", "official_rank", "predicted_rank", "rank_delta"),
        comparison,
    )
    return metrics


def save_settings(opt, candidates):
    settings = {
        "model": inference.MODEL,
        "revision": inference.REVISION,
        "sentence_transformers": version("sentence-transformers"),
        "years": opt.years,
        "cutoffs": opt.cutoffs,
        "group": opt.group,
        "include_press": opt.include_press,
        "device": opt.device,
        "batch_size": opt.batch_size,
        "db": str(opt.db.resolve()),
    }
    opt.output.mkdir(parents=True, exist_ok=False)
    print(f"出力先 {opt.output}  候補 {len(candidates)}字", flush=True)
    (opt.output / "run.json").write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_csv(opt.output / "candidates.csv", ("kanji", "meaning"), candidates.items())


def run(db, opt):
    dates = load_dates()
    candidates = dataset.candidates(db, opt.group)
    save_settings(opt, candidates)
    model = None
    results = []
    for year in opt.years:
        period = dataset.period(db, year)
        announced, source = dates[year]
        if period and period.announced != announced:
            raise ValueError(f"{year}年の発表日がDBとannouncements.csvで一致しない")
        if not period or (source == "press" and not opt.include_press):
            status = "missing_event" if not period else "press_excluded"
            print(f"{year}年 {status}")
            results.append({"year": year, "date_source": source, "status": status})
            continue

        ends = {key: period.end(key) for key in opt.cutoffs}
        rows = dataset.headlines(db, year, max(ends.values()))
        folder = opt.output / str(year)
        folder.mkdir()
        save_inputs(folder, rows, ends)
        sizes = {
            key: sum(row[0] <= end.isoformat() for row in rows)
            for key, end in ends.items()
        }
        if rows:
            if model is None:
                print("漢字の意味をベクトル化中", flush=True)
                model = load_model(opt)
                meanings = inference.encode(
                    model, list(candidates.values()), opt.batch_size
                )
            print(f"{year}年 見出し{len(rows)}件をベクトル化中", flush=True)
            rankings = inference.predict(
                model,
                list(candidates),
                meanings,
                [r[1] for r in rows],
                [size for size in sizes.values() if size],
                opt.batch_size,
            )
            # その年の全条件で順位を確定してから正解を取得する。
            official = dict(db.execute(dataset.RESULTS, (year,)))

        for key, end in ends.items():
            n = sizes[key]
            missing = (
                (end - date(year, 1, 1)).days + 1 - len({row[0] for row in rows[:n]})
            )
            result = {
                "year": year,
                "cutoff": key,
                "end_on": end,
                "date_source": source,
                "headlines": n,
                "missing_days": missing,
                "status": "ok" if n else "no_news",
            }
            results.append(result)
            if not n:
                print(f"{year}年 {key} 対象記事なし")
                continue
            target = folder / key
            target.mkdir()
            ranking = rankings[n]
            result.update(save_result(target, ranking, official))
            result["first"] = ranking[0].kanji
            print(
                f"{year}年 {key} {n}件 / 記事なし{missing}日 / 予測1位 {ranking[0].kanji} / "
                f"1位的中 {result['hit_at_1']} / 上位一致 {result['overlap_at_20']}/{RANKING_SIZE}"
            )
    write_csv(
        opt.output / "summary.csv",
        SUMMARY,
        ([r.get(col) for col in SUMMARY] for r in results),
    )
    return int(any(r["status"] != "ok" for r in results))


def main(argv=None):
    opt = options(argv)
    try:
        with closing(
            sqlite3.connect(opt.db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            return run(db, opt)
    except PackageNotFoundError:
        print(
            "推論には uv run --group modeling python -m modeling を使用",
            file=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"推論を中止 {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
