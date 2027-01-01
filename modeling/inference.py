from dataclasses import dataclass

import numpy as np

from scraping.config import RANKING_SIZE

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
CHUNK_SIZE = 1024


@dataclass(frozen=True)
class Prediction:
    rank: int
    kanji: str
    mean_cosine: float
    score: float


def encode(model, texts, batch_size):
    vectors = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    if not np.isfinite(vectors).all() or not np.allclose(
        np.linalg.norm(vectors, axis=1), 1, atol=1e-4
    ):
        raise ValueError("正規化済みの埋め込みを取得できない")
    return vectors


def rank(chars, meanings, headline_sum, count):
    # 単位ベクトル同士の内積の平均。見出し平均は再正規化しない。
    similarities = meanings @ (headline_sum / count)
    low, high = similarities.min(), similarities.max()
    if low == high:
        raise ValueError("全候補が同点のため順位を決定できない")
    scores = (similarities - low) / (high - low)
    # 同点は候補の並び（Unicode順）で決定する。
    return [
        Prediction(pos, chars[i], float(similarities[i]), float(scores[i]))
        for pos, i in enumerate(np.argsort(-similarities, kind="stable"), 1)
    ]


def predict(model, chars, meanings, titles, sizes, batch_size):
    """掲載日順の見出しを一度だけ符号化し、各締め日の累積値から順位を返す。"""
    total = np.zeros(meanings.shape[1], dtype=np.float64)
    offset = 0
    rankings = {}
    for count in sorted(set(sizes)):
        if not 0 < count <= len(titles):
            raise ValueError("予測対象の見出し件数が不正")
        while offset < count:
            stop = min(offset + CHUNK_SIZE, count)
            vectors = encode(model, titles[offset:stop], batch_size)
            total += vectors.sum(axis=0, dtype=np.float64)
            offset = stop
        rankings[count] = rank(chars, meanings, total, count)
    return rankings


def evaluate(predictions, official):
    if len(official) != RANKING_SIZE or 1 not in official.values():
        raise ValueError("公式順位表が不完全")
    ranks = {p.kanji: p.rank for p in predictions}
    rows = []
    for char, actual in official.items():
        predicted = ranks.get(char)
        delta = predicted - actual if predicted and predicted <= RANKING_SIZE else None
        rows.append((char, actual, predicted, delta))
    return {
        "hit_at_1": int(official.get(predictions[0].kanji) == 1),
        "overlap_at_20": sum(delta is not None for *_, delta in rows),
        "outside_candidates": "".join(char for char in official if char not in ranks),
    }, rows
