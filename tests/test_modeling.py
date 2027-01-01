import csv
from contextlib import closing

import numpy as np
import pytest

from modeling import __main__ as cli
from modeling import dataset, inference
from scraping import storage

CHARS = "一二三四五六七八九十百千万億兆京上下左右"
DAY = "2027-01-01"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def test_mean_cosine_and_cutoffs(monkeypatch):
    class Encoder:
        def encode(self, texts, **kwargs):
            assert kwargs["normalize_embeddings"]
            return np.array(texts)

    monkeypatch.setattr(inference, "CHUNK_SIZE", 2)
    meanings = np.array([[1, 0], [0, 1], [-1, 0], [1, 0]])
    titles = [[1, 0], [0, 1], [0, 1], [0, -1]]
    results = inference.predict(Encoder(), "一二三四", meanings, titles, [4, 3, 3], 2)
    for n, ranking in results.items():
        expected = (meanings @ np.array(titles[:n]).T).mean(axis=1)
        assert [p.mean_cosine for p in ranking] == pytest.approx(
            sorted(expected, reverse=True)
        )
        assert ranking[0].score == 1 and ranking[-1].score == 0
    assert "".join(p.kanji for p in results[3]) == "二一四三"
    assert "".join(p.kanji for p in results[4]) == "一二四三"


def test_official_tie_and_outside_candidate():
    official = {c: i for i, c in enumerate(CHARS, 1)}
    official["三"] = 2
    ranking = [
        inference.Prediction(i, c, 0, 0) for i, c in enumerate(CHARS[:-1] + "外", 1)
    ]
    metrics, rows = inference.evaluate(ranking, official)
    assert metrics == {"hit_at_1": 1, "overlap_at_20": 19, "outside_candidates": "右"}
    assert rows[2] == ("三", 2, 3, 1)
    assert rows[-1] == ("右", 20, None, None)


def test_final_year_requires_explicit_selection():
    assert cli.options([]).years == [2025]
    assert cli.options(["--final"]).years == [2026]
    for args in (
        ["--years", "2025-2026"],
        ["--final", "--years", "2025"],
        ["--final", "--cutoff", "both"],
    ):
        with pytest.raises(SystemExit):
            cli.options(args)


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setitem(dataset.GROUPS, "joyo", ("k.is_joyo_kanji=1", len(CHARS)))
    monkeypatch.setattr(cli, "version", lambda _: "test")
    path = tmp_path / "test.sqlite3"
    with closing(storage.connect(path)) as db:
        for c in CHARS:
            storage.save_character(
                db,
                (c, 1, True, False, "2級", 1, DAY, "link"),
                [c + "の意味", "次の語義"],
                [],
                [],
            )
        event = (2025, "2025-12-09", "2025-12-12", 1000, "source")
        storage.save_votes(
            db, event, {c: (i, 21 - i, "link") for i, c in enumerate(CHARS, 1)}
        )
        storage.save_news(
            db,
            [
                (title, day, str(i), result, 1, "社会", None, DAY)
                for i, (title, day, result) in enumerate(
                    [
                        ("前年", "2024-12-31", False),
                        ("結果記事", "2025-01-01", True),
                        ("締切当日", "2025-12-09", False),
                        ("翌日", "2025-12-10", False),
                        ("発表前日", "2025-12-11", False),
                        ("発表当日", "2025-12-12", False),
                    ]
                )
            ],
        )
    return path


def test_cli_uses_only_meanings_and_eligible_titles(sample, tmp_path, monkeypatch):
    seen = []

    class Encoder:
        def encode(self, texts, **kwargs):
            seen.extend(texts)
            return np.array(
                [
                    [1, 0] if text in ("締切当日", "一の意味 次の語義") else [0, 1]
                    for text in texts
                ]
            )

    monkeypatch.setattr(cli, "load_model", lambda _: Encoder())
    folder = tmp_path / "run"
    args = ["--db", str(sample), "--cutoff", "both", "--output", str(folder)]
    before = sample.read_bytes()
    assert cli.main(args) == 0
    assert sample.read_bytes() == before
    assert seen == [c + "の意味 次の語義" for c in sorted(CHARS)] + [
        "締切当日",
        "翌日",
        "発表前日",
    ]
    first, second = read_csv(folder / "summary.csv")
    assert (first["headlines"], first["hit_at_1"], first["missing_days"]) == (
        "1",
        "1",
        "342",
    )
    assert (second["headlines"], second["hit_at_1"], second["missing_days"]) == (
        "3",
        "0",
        "342",
    )
    assert len(read_csv(folder / "2025/announced/top20.csv")) == 20
    assert read_csv(folder / "2025/closed/comparison.csv")[0]["rank_delta"] == "0"
    assert [r["count"] for r in read_csv(folder / "2025/coverage.csv")] == ["1", "3"]
    assert cli.main(args) == 1  # 前の試行結果を上書きしない


def test_incomplete_inputs(sample, tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "load_model", lambda _: pytest.fail("入力不足時はモデル不要")
    )
    with closing(storage.connect(sample)) as db:
        with pytest.raises(ValueError, match="20/6355"):
            dataset.candidates(db, "jis")
        db.execute("DELETE FROM news_articles")
        db.commit()
    folder = tmp_path / "run"
    assert (
        cli.main(["--db", str(sample), "--years", "2024-2025", "--output", str(folder)])
        == 1
    )
    assert [r["status"] for r in read_csv(folder / "summary.csv")] == [
        "missing_event",
        "no_news",
    ]
