"""수강편람 청크를 임베딩해 fp_handbook_documents·fp_handbook_chunks에 적재한다.

입력: scripts/build_handbook_chunks.py가 만든 data/build/handbook/<handbook_id>.{document.json,chunks.jsonl}
기본은 dry-run: 청크 파일을 검증하고 요약만 보여 준다(임베딩 API·DB를 부르지 않는다).
`--apply`일 때만 임베딩(EMBEDDING_MODEL·EMBEDDING_DIM)을 모두 만든 뒤 DB에 쓴다(사람이 실행).
임베딩 도중 실패하면 DB에는 아무것도 쓰지 않는다. 적재 뒤 `--query`로 검색을 확인할 수 있다.

실행: uv run python -m scripts.load_handbook [--apply] [--term 2026-1] [--query "질문"]
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from core.config import Settings, load_local_settings
from core.embedding import create_gemini_embedder
from core.handbook import HandbookChunk, handbook_id_for
from core.rag import search_handbook
from core.repo import VECTOR_DIM, create_repo

ROOT = Path(__file__).resolve().parents[1]
CHUNK_DIR = ROOT / "data" / "build" / "handbook"
ROUND_DIGITS = 8  # DB 벡터는 float4라 그 이상 자릿수는 의미가 없다(요청 크기만 커진다)


class HandbookDocument(BaseModel):
    id: str
    term: str
    title: str
    file_name: str
    file_sha256: str = Field(min_length=64, max_length=64)
    page_count: int = Field(ge=1)
    published_url: str | None = None


def load_build(directory: Path, handbook_id: str) -> tuple[HandbookDocument, list[HandbookChunk]]:
    doc_path = directory / f"{handbook_id}.document.json"
    chunk_path = directory / f"{handbook_id}.chunks.jsonl"
    if not (doc_path.exists() and chunk_path.exists()):
        raise SystemExit(
            f"{chunk_path.name}·{doc_path.name}가 없다. 먼저 scripts.build_handbook_chunks"
        )
    doc = HandbookDocument.model_validate_json(doc_path.read_text("utf-8"))
    lines = chunk_path.read_text("utf-8").splitlines()
    chunks = [HandbookChunk.model_validate_json(x) for x in lines if x.strip()]
    return doc, chunks


def validate(doc: HandbookDocument, chunks: Sequence[HandbookChunk], handbook_id: str) -> None:
    errors = []
    if doc.id != handbook_id:
        errors.append(f"문서 id {doc.id} ≠ {handbook_id}")
    if not chunks:
        errors.append("청크가 없다")
    if dup := [k for k, n in Counter(c.id for c in chunks).items() if n > 1]:
        errors.append(f"청크 id 중복: {dup[:5]}")
    if other := {c.handbook_id for c in chunks} - {handbook_id}:
        errors.append(f"다른 문서의 청크: {sorted(other)}")
    if bad := [c.id for c in chunks if not 1 <= c.page_start <= c.page_end <= doc.page_count]:
        errors.append(f"쪽 범위가 잘못된 청크: {bad[:5]}")
    if errors:
        raise SystemExit("청크 검증 실패:\n- " + "\n- ".join(errors))


def chunk_rows(
    chunks: Sequence[HandbookChunk], vectors: Sequence[Sequence[float]], model: str
) -> list[dict[str, Any]]:
    if len(chunks) != len(vectors):
        raise ValueError("청크와 임베딩 개수가 다르다")
    return [
        {
            "id": c.id,
            "handbook_id": c.handbook_id,
            "page_start": c.page_start,
            "page_end": c.page_end,
            "section_path": c.section_path,
            "kind": c.kind.value,
            "content": c.content,
            "embedding": [round(v, ROUND_DIGITS) for v in vec],
            "embed_model": model,
        }
        for c, vec in zip(chunks, vectors, strict=True)
    ]


def summary(doc: HandbookDocument, chunks: Sequence[HandbookChunk], s: Settings) -> str:
    kinds = Counter(c.kind.value for c in chunks)
    chars = sum(len(c.content) for c in chunks)
    return "\n".join(
        [
            f"문서: {doc.id} — {doc.title} ({doc.page_count}쪽, sha256 {doc.file_sha256[:12]}…)",
            f"청크: {len(chunks)}개 ({', '.join(f'{k} {n}' for k, n in sorted(kinds.items()))}), "
            f"본문 {chars:,}자",
            f"임베딩: {s.EMBEDDING_MODEL} · {s.EMBEDDING_DIM}차원",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--apply", action="store_true", help="임베딩을 만들고 DB에 적재 (기본: dry-run)"
    )
    parser.add_argument("--term", help="실제 원본 학기 (기본: PLANNING_DATA_TERM)")
    parser.add_argument("--dir", type=Path, default=CHUNK_DIR)
    parser.add_argument("--query", help="적재 뒤(또는 적재 없이) DB 검색을 확인할 질문")
    parser.add_argument("-k", type=int, default=5)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    s = load_local_settings()
    hid = handbook_id_for(args.term or s.PLANNING_DATA_TERM)
    doc, chunks = load_build(args.dir, hid)
    validate(doc, chunks, hid)
    print(summary(doc, chunks, s))
    if s.EMBEDDING_DIM != VECTOR_DIM:
        raise SystemExit(
            f"EMBEDDING_DIM {s.EMBEDDING_DIM} ≠ DB 벡터 차원 {VECTOR_DIM} (sql/fp_0003). "
            "차원을 바꾸려면 새 fp_ SQL로 컬럼·함수를 먼저 바꾼다"
        )
    if not (args.apply or args.query):
        print("\ndry-run: 적재하려면 --apply (임베딩 API와 DB를 부른다)")
        return 0

    if not s.has_supabase:
        raise SystemExit("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다 (.streamlit/secrets.toml)")
    if not s.has_gemini:
        raise SystemExit("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
    embedder = create_gemini_embedder(s.GEMINI_API_KEY, s.EMBEDDING_MODEL, s.EMBEDDING_DIM)
    repo = create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())

    if args.apply:
        print("\n임베딩 중…", flush=True)
        vectors = embedder.embed_documents(
            [c.content for c in chunks], titles=[c.section_path for c in chunks]
        )
        print(f"임베딩 완료: 요청 {embedder.requests}번")
        repo.upsert_handbook_document(doc.model_dump())
        upserted, deleted = repo.replace_handbook_chunks(
            hid, chunk_rows(chunks, vectors, s.EMBEDDING_MODEL)
        )
        stored = repo.count_handbook_chunks(hid, s.EMBEDDING_MODEL)
        print(f"적재 완료: 청크 {upserted}개 upsert, 옛 청크 {deleted}개 삭제, DB {stored}개")
        if stored != len(chunks):
            raise SystemExit(f"DB 청크 수 {stored} ≠ 파일 청크 수 {len(chunks)}")

    if args.query:
        print(f"\n검색: {args.query}")
        for hit in search_handbook(repo, embedder, args.query, handbook_id=hid, k=args.k):
            preview = json.dumps(hit.content[:80], ensure_ascii=False)
            print(f"{hit.score:.3f} {hit.id} [{hit.section_path}] {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
