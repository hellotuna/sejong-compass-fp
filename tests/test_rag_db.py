"""수강편람 검색 확인 (실제 DB + 임베딩 API).

실행: `uv run pytest -m "db and live" tests/test_rag_db.py`
조건: `sql/fp_0003_handbook.sql` 적용, `scripts.load_handbook --apply` 적재, Supabase·Gemini 키.
평가 질문(tests/eval/handbook_retrieval.jsonl)을 DB 검색 경로로 다시 돌려 오프라인 비교 결과와 비슷한지 본다.
"""

import pytest

from core.config import load_local_settings
from core.embedding import create_gemini_embedder
from core.handbook import handbook_id_for
from core.rag import search_handbook
from core.repo import create_repo
from scripts.compare_embeddings import CHUNK_DIR, is_gold, load_eval

pytestmark = [pytest.mark.db, pytest.mark.live]

MIN_HIT_AT_5 = 0.85  # 오프라인 비교(docs/reports/embedding-comparison-*.md)보다 조금 낮게


@pytest.fixture(scope="module")
def settings():
    s = load_local_settings()
    if not (s.has_supabase and s.has_gemini):
        pytest.skip("Supabase 또는 Gemini 설정이 없다")
    return s


@pytest.fixture(scope="module")
def repo(settings):
    return create_repo(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY.get_secret_value())


@pytest.fixture(scope="module")
def handbook_id(settings):
    return handbook_id_for(settings.PLANNING_DATA_TERM)


def test_적재한_청크_수가_청크_파일과_같다(repo, settings, handbook_id):
    path = CHUNK_DIR / f"{handbook_id}.chunks.jsonl"
    if not path.exists():
        pytest.skip(f"{path.name}가 없다")
    expected = sum(1 for line in path.read_text("utf-8").splitlines() if line.strip())
    assert repo.count_handbook_chunks(handbook_id, settings.EMBEDDING_MODEL) == expected


def test_평가_질문을_DB_검색으로_찾는다(repo, settings, handbook_id):
    embedder = create_gemini_embedder(
        settings.GEMINI_API_KEY, settings.EMBEDDING_MODEL, settings.EMBEDDING_DIM
    )
    items = load_eval()
    found = []
    for item in items:
        hits = search_handbook(repo, embedder, item.question, handbook_id=handbook_id, k=5)
        assert len(hits) == 5 and all(h.id.startswith(f"{handbook_id}:") for h in hits)
        assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
        found.append(any(is_gold(item, h) for h in hits))
    rate = sum(found) / len(items)
    missed = [it.id for it, ok in zip(items, found, strict=True) if not ok]
    assert rate >= MIN_HIT_AT_5, f"Hit@5 {rate:.0%}, 못 찾은 질문 {missed}"
