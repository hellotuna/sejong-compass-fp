"""임베딩 검색: 수강편람 청크(fp_match_handbook_chunks)와 관심 분야 교과목(fp_match_courses).

질문과 문서는 같은 임베딩 모델·차원이어야 한다. DB 함수가 모델 이름으로 거르므로
설정(EMBEDDING_MODEL)을 바꾸고 다시 적재하지 않으면 결과가 비어 있다.
점수 임계값(낮으면 답하지 않기)은 도구(agent-spec T3)에서 정한다.
"""

from collections.abc import Iterable
from typing import Any, Protocol

from core.embedding import Embedder
from core.models import CourseMatch, HandbookHit

DEFAULT_TOP_K = 5
MAX_TOP_K = 20
DEFAULT_COURSE_K = 10
MAX_COURSE_K = 50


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


class CourseIndex(Protocol):
    def match_courses(
        self,
        embedding: list[float],
        *,
        embed_model: str,
        k: int,
        restrict_to: list[str] | None = None,
    ) -> list[dict[str, Any]]: ...


def search_courses(
    index: CourseIndex,
    embedder: Embedder,
    interest: str,
    *,
    k: int = DEFAULT_COURSE_K,
    restrict_to: Iterable[str] | None = None,
) -> list[CourseMatch]:
    """관심 분야와 가까운 과목. restrict_to(후보 학수번호)가 빈 목록이면 API를 부르지 않고 빈 결과."""
    text = interest.strip()
    if not text:
        raise ValueError("관심 분야가 비어 있다")
    if not 1 <= k <= MAX_COURSE_K:
        raise ValueError(f"k는 1~{MAX_COURSE_K} 사이여야 한다")
    codes = None if restrict_to is None else sorted(set(restrict_to))
    if codes == []:
        return []
    rows = index.match_courses(
        embedder.embed_query(text), embed_model=embedder.model, k=k, restrict_to=codes
    )
    hits = [CourseMatch.model_validate(row) for row in rows]
    return sorted(hits, key=lambda h: h.similarity, reverse=True)
