"""수강편람 검색용 임베딩 후보를 평가 질문으로 비교한다 (DB에 쓰지 않는다).

후보:
- BM25: 글자 2-gram BM25 (API 없음, 기준선)
- gemini-embedding-2, gemini-embedding-001 — 각각 3072·1536·768차원.
  모델마다 3072차원으로 한 번만 임베딩하고 앞부분을 잘라 다시 정규화한다(MRL).
  잘라 쓴 값이 그 차원을 API에 직접 요청한 값과 같은지 몇 개로 확인해 점검표에 남긴다.
- RRF: BM25와 가장 좋은 임베딩 후보의 순위 결합(k=60) — M2 키워드 보조 검색 판단용 참고

정답: 평가 질문의 gold_pages 쪽을 덮고 must_contain 문구를 모두 담은 청크. 지표: Hit@1·3·5, MRR@10.
보내는 글은 공개 문서(수강편람) 청크와 평가 질문뿐이다(개인정보 없음).
임베딩은 data/build/embeddings/에 저장해 다시 부르지 않는다(모델·용도·입력 글의 sha256으로 찾는다).

실행: uv run python -m scripts.compare_embeddings [--models gemini-embedding-2,gemini-embedding-001]
"""

import argparse
import datetime as dt
import hashlib
import math
import re
import statistics
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from core.config import load_local_settings
from core.embedding import GeminiEmbedder, create_gemini_embedder, format_document, format_query
from core.handbook import HandbookChunk, embedding_text, handbook_id_for
from core.models import HandbookHit

ROOT = Path(__file__).resolve().parents[1]
CHUNK_DIR = ROOT / "data" / "build" / "handbook"
CACHE_DIR = ROOT / "data" / "build" / "embeddings"
EVAL_PATH = ROOT / "tests" / "eval" / "handbook_retrieval.jsonl"
REPORT_DIR = ROOT / "docs" / "reports"
FULL_DIM = 3072
DIMS = (3072, 1536, 768)
CHECK_DIMS = (1536, 768)  # 잘라 쓴 값과 직접 요청한 값 비교
CHECK_DOCS = 3
TOP_K = 10
RRF_K = 60
# 유료 전환 시 참고 가격(1M 입력 토큰당 USD, 공식 가격표 2026-12-10 확인)
PRICE_PER_M = {"gemini-embedding-2": 0.20, "gemini-embedding-001": 0.15}


class EvalItem(BaseModel):
    id: str
    question: str
    gold_pages: list[int] = Field(min_length=1)
    must_contain: list[str] = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def is_gold(item: EvalItem, chunk: HandbookChunk | HandbookHit) -> bool:
    """정답 쪽을 덮고 근거 문구를 모두 담은 청크인가 (DB 검색 결과에도 쓴다)."""
    return any(chunk.page_start <= p <= chunk.page_end for p in item.gold_pages) and all(
        _squash(m) in _squash(chunk.content) for m in item.must_contain
    )


def load_eval(path: Path = EVAL_PATH) -> list[EvalItem]:
    lines = path.read_text("utf-8").splitlines()
    return [EvalItem.model_validate_json(x) for x in lines if x.strip()]


def gold_chunks(item: EvalItem, chunks: Sequence[HandbookChunk]) -> set[int]:
    return {i for i, c in enumerate(chunks) if is_gold(item, c)}


# ---------------------------------------------------------------- BM25 (글자 2-gram)


def bigrams(text: str) -> list[str]:
    grams: list[str] = []
    for tok in re.sub(r"[\W_]+", " ", text.lower()).split():
        grams += [tok] if len(tok) == 1 else [tok[i : i + 2] for i in range(len(tok) - 1)]
    return grams


class BM25:
    def __init__(self, docs: Sequence[Sequence[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.lens = [len(d) for d in docs]
        self.avg = statistics.mean(self.lens)
        df = Counter(g for tf in self.tf for g in tf)
        n = len(docs)
        self.idf = {g: math.log(1 + (n - m + 0.5) / (m + 0.5)) for g, m in df.items()}

    def scores(self, query: Sequence[str]) -> np.ndarray:
        out = np.zeros(len(self.tf))
        for g in set(query):
            idf = self.idf.get(g)
            if idf is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(g)
                if f:
                    norm = self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg)
                    out[i] += idf * f * (self.k1 + 1) / (f + norm)
        return out


# ---------------------------------------------------------------- 임베딩 캐시


def _key(model: str, task: str, text: str) -> str:
    return hashlib.sha256(f"{model}\x1f{task}\x1f{text}".encode()).hexdigest()


class Cache:
    def __init__(self, model: str):
        self.path = CACHE_DIR / f"{model}.npz"
        self.vecs: dict[str, np.ndarray] = {}
        if self.path.exists():
            data = np.load(self.path)
            self.vecs = dict(zip(data["keys"].tolist(), data["vecs"], strict=True))

    def save(self) -> None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        keys = list(self.vecs)
        vecs = np.stack([self.vecs[k] for k in keys]) if keys else np.zeros((0, FULL_DIM))
        np.savez(self.path, keys=np.array(keys), vecs=vecs.astype(np.float32))


def embed_all(
    embedder: GeminiEmbedder, cache: Cache, inputs: Sequence[str], task: str, label: str
) -> np.ndarray:
    keys = [_key(embedder.model, task, x) for x in inputs]
    missing = sorted(
        {k: x for k, x in zip(keys, inputs, strict=True) if k not in cache.vecs}.items()
    )
    step = embedder.batch_size
    for start in range(0, len(missing), step):
        part = missing[start : start + step]
        vecs = embedder.embed_inputs([x for _, x in part], task)
        cache.vecs.update(
            {k: np.asarray(v, dtype=np.float32) for (k, _), v in zip(part, vecs, strict=True)}
        )
        cache.save()  # 중간에 멈춰도 다시 실행하면 이어서 한다
        print(f"  {label}: {min(start + step, len(missing))}/{len(missing)}", flush=True)
    return np.stack([cache.vecs[k] for k in keys])


def _rows(mat: np.ndarray, dim: int) -> np.ndarray:
    m = mat[:, :dim].astype(np.float64)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def mrl_check(api_key, model: str, inputs: Sequence[str], full: np.ndarray) -> dict[int, float]:
    """앞 CHECK_DOCS개 문서를 작은 차원으로 직접 요청해, 3072차원을 잘라 정규화한 값과의 최소 코사인."""
    out = {}
    for dim in CHECK_DIMS:
        direct = np.asarray(
            create_gemini_embedder(api_key, model, dim).embed_inputs(
                list(inputs[:CHECK_DOCS]), "RETRIEVAL_DOCUMENT"
            )
        )
        out[dim] = float(np.min(np.sum(direct * _rows(full[:CHECK_DOCS], dim), axis=1)))
    return out


# ---------------------------------------------------------------- 평가


def ranking(scores: np.ndarray) -> list[int]:
    return np.argsort(-scores, kind="stable")[:TOP_K].tolist()


def rrf(*rankings: Sequence[int]) -> list[int]:
    score: Counter[int] = Counter()
    for rank in rankings:
        for r, i in enumerate(rank, start=1):
            score[i] += 1 / (RRF_K + r)
    return [i for i, _ in score.most_common(TOP_K)]


def first_hit(rank: Sequence[int], gold: set[int]) -> int | None:
    return next((r for r, i in enumerate(rank, start=1) if i in gold), None)


def metrics(hits: Sequence[int | None]) -> dict[str, float]:
    n = len(hits)
    return {
        "Hit@1": sum(h is not None and h <= 1 for h in hits) / n,
        "Hit@3": sum(h is not None and h <= 3 for h in hits) / n,
        "Hit@5": sum(h is not None and h <= 5 for h in hits) / n,
        "MRR@10": sum(1 / h for h in hits if h) / n,
    }


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def report(
    *,
    items: Sequence[EvalItem],
    chunks: Sequence[HandbookChunk],
    hits: dict[str, list[int | None]],
    tops: dict[str, list[list[int]]],
    checks: dict[str, dict[int, float]],
    usage: dict[str, tuple[int, int]],
    best: str,
) -> str:
    tags = Counter(t for it in items for t in it.tags)
    names = list(hits)
    lines = [
        f"# 수강편람 검색 임베딩 비교 — {dt.date.today().isoformat()}",
        "",
        f"- 청크: {len(chunks)}개 (`scripts/build_handbook_chunks.py`, 점검표 `handbook-chunks-*.md`)",
        f"- 평가 질문: {len(items)}개 (`tests/eval/handbook_retrieval.jsonl`) — "
        + ", ".join(f"{t} {n}개" for t, n in tags.most_common()),
        "- 정답 청크: 정답 쪽을 덮고 근거 문구를 모두 담은 청크. 지표는 상위 10개 안에서 계산",
        "- 임베딩 입력: gemini-embedding-2는 문서 `title: {구역 경로} | text: {본문}`, 질문 "
        "`task: search result | query: {질문}` / gemini-embedding-001은 task_type "
        "RETRIEVAL_DOCUMENT·RETRIEVAL_QUERY, 문서는 구역 경로를 첫 줄에 붙임",
        "- 1536·768차원은 3072차원 결과를 앞에서 잘라 다시 정규화한 값(아래 MRL 점검 참고)",
        "",
        "## 결과",
        "",
        "| 후보 | Hit@1 | Hit@3 | Hit@5 | MRR@10 | 표 Hit@5 | 구어체 Hit@5 |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in names:
        m = metrics(hits[name])
        by_tag = {
            t: metrics([h for h, it in zip(hits[name], items, strict=True) if t in it.tags])
            for t in ("table", "colloquial")
            if tags.get(t)
        }
        lines.append(
            f"| {name} | {_pct(m['Hit@1'])} | {_pct(m['Hit@3'])} | {_pct(m['Hit@5'])} | "
            f"{m['MRR@10']:.3f} | {_pct(by_tag['table']['Hit@5']) if 'table' in by_tag else '-'} | "
            f"{_pct(by_tag['colloquial']['Hit@5']) if 'colloquial' in by_tag else '-'} |"
        )
    lines += ["", f"MRR@10 기준 가장 좋은 임베딩 후보: **{best}**", ""]

    if checks:
        lines += [
            "## MRL 점검 (잘라 쓴 값 vs 직접 요청한 값)",
            "",
            f"문서 {CHECK_DOCS}개를 해당 차원으로 직접 요청해, 3072차원 결과를 잘라 정규화한 값과 코사인 유사도를 비교했다.",
            "",
            "| 모델 | 차원 | 최소 코사인 |",
            "|---|---|---|",
        ]
        for model, by_dim in checks.items():
            lines += [f"| {model} | {d} | {c:.5f} |" for d, c in by_dim.items()]
        lines.append("")

    if usage:
        lines += [
            "## API 사용량 (이번 실행, 캐시에 있던 것은 제외)",
            "",
            "| 모델 | 요청 수 | 입력 토큰(응답 기준) | 유료 전환 시 비용 |",
            "|---|---|---|---|",
        ]
        for model, (req, tok) in usage.items():
            price = PRICE_PER_M.get(model)
            cost = f"${tok / 1_000_000 * price:.4f}" if price and tok else "-"
            lines.append(f"| {model} | {req} | {tok:,} | {cost} |")
        lines += [
            "",
            "무료 등급으로 실행했다(과제용, D-1). 가격은 2026-12-10 공식 가격표 기준.",
            "",
        ]

    lines += [
        "## 질문별 순위 (상위 10 안의 첫 정답 순위, `-`는 10위 밖)",
        "",
        "| 질문 | 태그 | " + " | ".join(names) + " |",
        "|---|---|" + "---|" * len(names),
    ]
    for k, it in enumerate(items):
        ranks = [str(hits[n][k]) if hits[n][k] else "-" for n in names]
        lines.append(
            f"| {it.id} {it.question} | {', '.join(it.tags)} | " + " | ".join(ranks) + " |"
        )

    missed = [k for k in range(len(items)) if not (hits[best][k] and hits[best][k] <= 5)]
    lines += ["", f"## {best}가 5위 안에 못 찾은 질문 ({len(missed)}개)", ""]
    if missed:
        lines += ["| 질문 | 정답 쪽 | 1위로 찾은 청크 |", "|---|---|---|"]
        for k in missed:
            top = chunks[tops[best][k][0]]
            lines.append(
                f"| {items[k].id} {items[k].question} | {items[k].gold_pages} | "
                f"{top.id} ({top.section_path}) |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", default="gemini-embedding-2,gemini-embedding-001")
    parser.add_argument("--term", help="실제 원본 학기 (기본: PLANNING_DATA_TERM)")
    parser.add_argument("--no-mrl-check", action="store_true", help="차원 점검 요청을 생략")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    settings = load_local_settings()
    hid = handbook_id_for(args.term or settings.PLANNING_DATA_TERM)
    chunk_path = CHUNK_DIR / f"{hid}.chunks.jsonl"
    if not chunk_path.exists():
        raise SystemExit(f"{chunk_path}가 없다. 먼저 scripts.build_handbook_chunks를 실행")
    chunks = [
        HandbookChunk.model_validate_json(x) for x in chunk_path.read_text("utf-8").splitlines()
    ]
    items = load_eval()
    golds = [gold_chunks(it, chunks) for it in items]
    if missing := [it.id for it, g in zip(items, golds, strict=True) if not g]:
        raise SystemExit(f"정답 청크를 찾지 못한 평가 질문: {missing} (근거 문구·쪽을 확인)")

    hits: dict[str, list[int | None]] = {}
    tops: dict[str, list[list[int]]] = {}

    def add(name: str, ranks: list[list[int]]) -> None:
        tops[name] = ranks
        hits[name] = [first_hit(r, g) for r, g in zip(ranks, golds, strict=True)]

    bm25 = BM25([bigrams(embedding_text(c)) for c in chunks])
    add("BM25 (글자 2-gram)", [ranking(bm25.scores(bigrams(it.question))) for it in items])

    checks: dict[str, dict[int, float]] = {}
    usage: dict[str, tuple[int, int]] = {}
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if models and not settings.has_gemini:
        raise SystemExit("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
    for model in models:
        print(f"{model}:", flush=True)
        embedder = create_gemini_embedder(settings.GEMINI_API_KEY, model, FULL_DIM)
        cache = Cache(model)
        doc_inputs = [format_document(model, c.content, c.section_path) for c in chunks]
        docs = embed_all(embedder, cache, doc_inputs, "RETRIEVAL_DOCUMENT", "문서")
        queries = embed_all(
            embedder,
            cache,
            [format_query(model, it.question) for it in items],
            "RETRIEVAL_QUERY",
            "질문",
        )
        usage[model] = (embedder.requests, embedder.prompt_tokens)
        if not args.no_mrl_check:
            checks[model] = mrl_check(settings.GEMINI_API_KEY, model, doc_inputs, docs)
        for dim in DIMS:
            sims = _rows(queries, dim) @ _rows(docs, dim).T
            add(f"{model} · {dim}", [ranking(row) for row in sims])

    emb = [n for n in hits if not n.startswith("BM25")]
    best = max(emb, key=lambda n: metrics(hits[n])["MRR@10"]) if emb else next(iter(hits))
    if emb:
        add(
            f"RRF (BM25 + {best})",
            [rrf(a, b) for a, b in zip(tops["BM25 (글자 2-gram)"], tops[best], strict=True)],
        )

    path = REPORT_DIR / f"embedding-comparison-{dt.date.today().isoformat()}.md"
    path.write_text(
        report(
            items=items, chunks=chunks, hits=hits, tops=tops, checks=checks, usage=usage, best=best
        ),
        encoding="utf-8",
    )
    for name in hits:
        m = metrics(hits[name])
        print(f"{name}: Hit@1 {_pct(m['Hit@1'])} Hit@5 {_pct(m['Hit@5'])} MRR@10 {m['MRR@10']:.3f}")
    print(f"점검표: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
