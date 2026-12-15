"""개설 교과목의 개요·교과목표를 임베딩해 fp_course_embeddings에 적재한다.

대상: PLANNING_DATA_TERM에 개설된 과목. 기본은 dry-run(DB를 읽어 새로 만들 개수만 보여 준다).
`--apply`: 원문 해시가 없거나 바뀐 과목만 임베딩해 묶음마다 저장한다(중간에 멈추면 다시 실행해 이어서).
`--eval`: 평가 질문(tests/eval/course_interest.jsonl)을 DB에서 검색해 점검표를 docs/reports/에 쓴다.

무료 등급은 모델마다 하루 1,000건(묶음 안의 글 하나가 1건)까지다. 한도에 걸리면 한국 시간 저녁 이후 다시 실행한다.
실행: uv run python -m scripts.load_course_embeddings [--apply] [--eval]
"""

import argparse
import datetime as dt
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from google.genai.errors import APIError
from pydantic import BaseModel, Field

from core.config import load_local_settings
from core.course_text import CourseText, course_text
from core.embedding import DEFAULT_BATCH, Embedder, create_gemini_embedder
from core.rag import search_courses
from core.repo import VECTOR_DIM, Repo, create_repo

ROOT = Path(__file__).resolve().parents[1]
EVAL_PATH = ROOT / "tests" / "eval" / "course_interest.jsonl"
REPORT_DIR = ROOT / "docs" / "reports"
ROUND_DIGITS = 8
TOP_K = 10


class InterestItem(BaseModel):
    id: str
    question: str
    gold_codes: list[str] = Field(min_length=1)
    gold_names: list[str]


def load_eval(path: Path = EVAL_PATH) -> list[InterestItem]:
    lines = path.read_text("utf-8").splitlines()
    return [InterestItem.model_validate_json(x) for x in lines if x.strip()]


def offered_texts(repo: Repo, term: str) -> list[CourseText]:
    codes = {o["course_code"] for o in repo.list_offerings(term, ("id", "course_code"))}
    rows = repo.list_courses(codes, ("course_code", "name", "overview", "objectives"))
    return sorted(map(course_text, rows), key=lambda t: t.course_code)


def pending(texts: Sequence[CourseText], stored: Mapping[str, str]) -> list[CourseText]:
    return [t for t in texts if stored.get(t.course_code) != t.source_hash]


def embed_and_store(
    repo: Repo, embedder: Embedder, texts: Sequence[CourseText], batch_size: int = DEFAULT_BATCH
) -> int:
    done = 0
    for i in range(0, len(texts), batch_size):
        part = texts[i : i + batch_size]
        vectors = embedder.embed_documents([t.body for t in part], titles=[t.name for t in part])
        rows: list[dict[str, Any]] = [
            {
                "course_code": t.course_code,
                "embed_model": embedder.model,
                "source_hash": t.source_hash,
                "embedding": [round(v, ROUND_DIGITS) for v in vec],
            }
            for t, vec in zip(part, vectors, strict=True)
        ]
        done += repo.upsert_course_embeddings(rows)
        print(f"  {done}/{len(texts)}", flush=True)
    return done


def evaluate(
    repo: Repo, embedder: Embedder, texts: Sequence[CourseText]
) -> list[tuple[InterestItem, int | None, list[str]]]:
    """(질문, 상위 10 안의 첫 정답 순위, 상위 과목 학수번호)."""
    codes = [t.course_code for t in texts]
    out = []
    for item in load_eval():
        found = [
            h.course_code
            for h in search_courses(repo, embedder, item.question, k=TOP_K, restrict_to=codes)
        ]
        rank = next((r for r, c in enumerate(found, start=1) if c in item.gold_codes), None)
        out.append((item, rank, found))
    return out


def report(
    term: str,
    model: str,
    texts: Sequence[CourseText],
    results: Sequence[tuple[InterestItem, int | None, list[str]]],
) -> str:
    names = {t.course_code: t.name for t in texts}
    n = len(results)
    rates = {k: sum(r is not None and r <= k for _, r, _ in results) for k in (1, 3, 10)}
    only = [t for t in texts if t.name_only]
    lines = [
        f"# 교과목 임베딩 점검 — {term}",
        "",
        f"- 점검일: {dt.date.today().isoformat()} · 모델 `{model}` · {VECTOR_DIM}차원",
        f"- 대상: {term} 개설 과목 {len(texts)}개 (개요·교과목표가 모두 없어 과목명만 쓴 것 {len(only)}개)",
        f"- 평가 질문 {n}개: "
        + ", ".join(f"Hit@{k} {v}/{n} ({v / n:.0%})" for k, v in rates.items()),
        "- 정답 과목은 검색 전에 과목명·개요로 정했다. 정답 목록은 대표 과목이며 관련 과목 전체가 아니다",
        "",
        "## 질문별 결과",
        "",
        "| 질문 | 첫 정답 순위 | 상위 5개 |",
        "|---|---|---|",
    ]
    for item, rank, found in results:
        top = ", ".join(names[c] for c in found[:5])
        lines.append(f"| {item.id} {item.question} | {rank or '-'} | {top} |")
    lines += ["", "## 과목명만으로 임베딩한 과목", ""]
    lines += [f"- {t.course_code} {t.name}" for t in only]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="임베딩을 만들고 DB에 적재")
    parser.add_argument("--eval", action="store_true", help="평가 질문으로 DB 검색 점검표 작성")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    s = load_local_settings()
    if not s.has_supabase:
        raise SystemExit("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다 (.streamlit/secrets.toml)")
    if s.EMBEDDING_DIM != VECTOR_DIM:
        raise SystemExit(f"EMBEDDING_DIM {s.EMBEDDING_DIM} ≠ DB 벡터 차원 {VECTOR_DIM}")
    repo = create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())
    texts = offered_texts(repo, s.PLANNING_DATA_TERM)
    if not texts:
        raise SystemExit(f"{s.PLANNING_DATA_TERM} 개설 과목이 없다")
    todo = pending(texts, repo.course_embedding_hashes(s.EMBEDDING_MODEL))
    print(
        f"{s.PLANNING_DATA_TERM} 개설 과목 {len(texts)}개 "
        f"(과목명만 {sum(t.name_only for t in texts)}개), 새로 임베딩할 것 {len(todo)}개"
    )
    if not (args.apply or args.eval):
        print("dry-run: 적재하려면 --apply")
        return 0

    if not s.has_gemini:
        raise SystemExit("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
    embedder = create_gemini_embedder(s.GEMINI_API_KEY, s.EMBEDDING_MODEL, s.EMBEDDING_DIM)
    if args.apply:
        try:
            embed_and_store(repo, embedder, todo)
        except APIError as e:
            if e.code != 429:
                raise
            left = pending(texts, repo.course_embedding_hashes(s.EMBEDDING_MODEL))
            raise SystemExit(
                f"Gemini 사용 한도 초과(429). 저장된 것은 남아 있고 {len(left)}개가 남았다. "
                "한도가 풀린 뒤 --apply를 다시 실행하면 이어서 한다"
            ) from None
        left = pending(texts, repo.course_embedding_hashes(s.EMBEDDING_MODEL))
        if left:
            raise SystemExit(f"적재되지 않은 과목 {len(left)}개")
        print(f"적재 완료: {len(todo)}개, DB에 개설 과목 {len(texts)}개 모두 있음")
    if args.eval:
        results = evaluate(repo, embedder, texts)
        path = REPORT_DIR / f"course-embeddings-{s.PLANNING_DATA_TERM}.md"
        body = report(s.PLANNING_DATA_TERM, s.EMBEDDING_MODEL, texts, results)
        path.write_text(body, encoding="utf-8")
        print("\n".join(body.splitlines()[2:8]))
        print(f"점검표: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
