"""수강편람 검색: 질문을 임베딩해 DB(fp_match_handbook_chunks)에서 가까운 청크를 찾는다.

질문과 청크는 같은 임베딩 모델·차원이어야 한다. DB 함수가 모델 이름으로 청크를 거르므로
설정(EMBEDDING_MODEL)을 바꾸고 다시 적재하지 않으면 결과가 비어 있다.
점수 임계값(낮으면 답하지 않기)은 도구(agent-spec T3)에서 정한다.
"""

from typing import Any, Protocol

from core.embedding import Embedder
from core.models import HandbookHit

DEFAULT_TOP_K = 5
MAX_TOP_K = 20


class HandbookIndex(Protocol):
    def match_handbook_chunks(
        self, embedding: list[float], *, handbook_id: str, embed_model: str, k: int
    ) -> list[dict[str, Any]]: ...


def search_handbook(
    index: HandbookIndex,
    embedder: Embedder,
    query: str,
    *,
    handbook_id: str,
    k: int = DEFAULT_TOP_K,
) -> list[HandbookHit]:
    """점수 높은 순 청크 목록. 질문이 비었거나 k가 범위 밖이면 ValueError."""
    text = query.strip()
    if not text:
        raise ValueError("검색할 질문이 비어 있다")
    if not 1 <= k <= MAX_TOP_K:
        raise ValueError(f"k는 1~{MAX_TOP_K} 사이여야 한다")
    rows = index.match_handbook_chunks(
        embedder.embed_query(text), handbook_id=handbook_id, embed_model=embedder.model, k=k
    )
    hits = [HandbookHit.model_validate({**row, "score": row["similarity"]}) for row in rows]
    return sorted(hits, key=lambda h: h.score, reverse=True)
