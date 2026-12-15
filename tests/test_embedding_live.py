"""실제 Gemini 임베딩 API 호출 (`uv run pytest -m live`, GEMINI_API_KEY 필요).

보내는 글은 짧은 합성 문장뿐이다.
"""

import math

import pytest

from core.config import load_local_settings
from core.embedding import create_gemini_embedder

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def embedder():
    s = load_local_settings()
    if not s.has_gemini:
        pytest.skip("GEMINI_API_KEY 설정이 없다")
    return create_gemini_embedder(s.GEMINI_API_KEY, s.EMBEDDING_MODEL, s.EMBEDDING_DIM)


def test_설정한_차원의_정규화된_벡터를_받고_관련_문서가_더_가깝다(embedder):
    query = embedder.embed_query("한 학기에 최대 몇 학점까지 신청할 수 있어?")
    docs = embedder.embed_documents(
        ["재학생은 학기당 최대 18학점까지 수강신청할 수 있다.", "도서관은 오전 9시에 문을 연다."],
        titles=["수강신청 > 신청학점", "시설 안내"],
    )

    assert len(query) == embedder.dim and all(len(d) == embedder.dim for d in docs)
    assert math.isclose(sum(v * v for v in query), 1.0, rel_tol=1e-6)
    related, unrelated = (sum(a * b for a, b in zip(query, d, strict=True)) for d in docs)
    assert related > unrelated
    assert embedder.requests == 2
