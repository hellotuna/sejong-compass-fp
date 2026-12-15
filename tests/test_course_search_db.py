"""관심 분야 과목 검색 확인 (실제 DB + 임베딩 API, 질문 수만큼 무료 한도를 쓴다).

실행: `uv run pytest -m "db and live" tests/test_course_search_db.py`
조건: `sql/fp_0004` 적용, `scripts.load_course_embeddings --apply` 적재.
"""

import pytest

from core.config import load_local_settings
from core.embedding import create_gemini_embedder
from core.rag import search_courses
from core.repo import create_repo
from scripts.load_course_embeddings import load_eval, offered_texts, pending

pytestmark = [pytest.mark.db, pytest.mark.live]


@pytest.fixture(scope="module")
def settings():
    s = load_local_settings()
    if not (s.has_supabase and s.has_gemini):
        pytest.skip("Supabase 또는 Gemini 설정이 없다")
    return s


@pytest.fixture(scope="module")
def repo(settings):
    return create_repo(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY.get_secret_value())


def test_개설_과목이_모두_최신_원문으로_적재돼_있다(repo, settings):
    texts = offered_texts(repo, settings.PLANNING_DATA_TERM)
    assert texts and pending(texts, repo.course_embedding_hashes(settings.EMBEDDING_MODEL)) == []


def test_후보_학수번호_안에서만_찾는다(repo, settings):
    embedder = create_gemini_embedder(
        settings.GEMINI_API_KEY, settings.EMBEDDING_MODEL, settings.EMBEDDING_DIM
    )
    item = load_eval()[0]
    allowed = {c for it in load_eval()[:3] for c in it.gold_codes}
    hits = search_courses(repo, embedder, item.question, k=3, restrict_to=allowed)
    assert len(hits) == 3 and {h.course_code for h in hits} <= allowed
    assert hits[0].course_code in item.gold_codes
