"""Agent 도구 5종. LLM은 도구와 검색어만 고르고, 계산·검색은 `core/` 함수가 한다.

학생 정보와 학기는 도구 인자로 받지 않는다. 질문 하나마다 `Toolbox`를 만들어 주입하며,
도구 결과는 검증에 쓰도록 `Toolbox`에 그대로 모아 둔다.
"""

import logging
from collections.abc import Sequence
from enum import StrEnum
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from core.credit_limit import EVIDENCE_QUERY, CreditLimit
from core.embedding import Embedder
from core.models import CompletionType, CourseMatch, HandbookHit
from core.progress import (
    RETAKE_QUERY,
    Progress,
    RetakeCandidate,
    retake_lines,
    summary_lines,
)
from core.rag import search_courses, search_handbook
from core.recommend import Candidate, rank_by_interest

log = logging.getLogger(__name__)

HANDBOOK_K = 6
MAX_CANDIDATES = 12

TOOL_LABELS = {
    "get_progress": "학업현황 조회",
    "recommend_courses": "과목 추천 계산",
    "search_regulations": "학사규정 검색",
    "get_credit_limit": "최대 신청 학점 계산",
    "get_retake_courses": "재수강 가능 과목 조회",
}


class Category(StrEnum):
    MAJOR_REQUIRED = "전공필수"
    MAJOR_ELECTIVE = "전공선택"
    MAJOR_BASIC = "전공기초"
    LIBERAL = "교양"


_MAJOR = {
    Category.MAJOR_REQUIRED: CompletionType.MAJOR_REQUIRED,
    Category.MAJOR_ELECTIVE: CompletionType.MAJOR_ELECTIVE,
    Category.MAJOR_BASIC: CompletionType.MAJOR_BASIC,
}


class NoArgs(BaseModel):
    pass


class RecommendArgs(BaseModel):
    interest: str = Field(default="", max_length=100, description="관심 분야 핵심어. 없으면 빈 값")
    category: Category | None = Field(default=None, description="학생이 지정한 이수구분")


class RegulationArgs(BaseModel):
    query: str = Field(min_length=1, max_length=200, description="수강편람에서 찾을 내용")


def in_category(c: Candidate, category: Category) -> bool:
    if category is Category.LIBERAL:
        return c.completion_type not in _MAJOR.values()
    return c.completion_type is _MAJOR[category]


class Toolbox:
    def __init__(
        self,
        *,
        progress: Progress,
        candidates: Sequence[Candidate],
        index: Any,
        embedder: Embedder | None,
        handbook_id: str,
    ):
        self._progress = progress
        self._candidates = candidates
        self._index = index
        self._embedder = embedder
        self._handbook_id = handbook_id
        # 이번 질문에서 도구가 실제로 돌려준 자료
        self.progress: Progress | None = None
        self.candidates: list[Candidate] = []
        self.hits: list[HandbookHit] = []
        self.credit_limit: CreditLimit | None = None
        self.retakes: list[RetakeCandidate] | None = None
        self.failures: list[str] = []

    def get_progress(self) -> str:
        self.progress = self._progress
        return "\n".join(summary_lines(self._progress))

    def get_credit_limit(self) -> str:
        """계산 결과와 함께 근거로 보여 줄 수강편람 조각도 찾아 둔다."""
        self.credit_limit = self._progress.credit_limit
        self.search_regulations(EVIDENCE_QUERY)
        return "\n".join(self.credit_limit.lines()) if self.credit_limit else "계산할 수 없음"

    def get_retake_courses(self) -> str:
        self.retakes = self._progress.retakes
        self.search_regulations(RETAKE_QUERY)
        return "\n".join(retake_lines(self.retakes))

    def recommend_courses(self, interest: str = "", category: Category | None = None) -> str:
        pool = [c for c in self._candidates if category is None or in_category(c, category)]
        matches: list[CourseMatch] = []
        if interest.strip() and self._embedder is not None:
            try:
                codes = [c.course_code for c in pool]
                matches = search_courses(
                    self._index, self._embedder, interest, k=50, restrict_to=codes
                )
            except Exception as e:  # 임베딩 한도·네트워크: 관심 분야 없이 순서를 정한다
                self._fail("과목 검색", e)
        ranked = rank_by_interest(pool, matches)[:MAX_CANDIDATES]
        known = {c.course_code for c in self.candidates}
        self.candidates += [c for c in ranked if c.course_code not in known]
        return f"추천 후보 {len(ranked)}과목"

    def search_regulations(self, query: str) -> str:
        if self._embedder is None:
            return "수강편람 검색을 쓸 수 없음"
        try:
            hits = search_handbook(
                self._index, self._embedder, query, handbook_id=self._handbook_id, k=HANDBOOK_K
            )
        except Exception as e:
            self._fail("수강편람 검색", e)
            return "수강편람 검색 실패"
        known = {h.id for h in self.hits}
        self.hits += [h for h in hits if h.id not in known]
        return f"수강편람 {len(hits)}곳 찾음"

    def _fail(self, what: str, e: Exception) -> None:
        log.warning("%s 실패: %s", what, type(e).__name__)
        self.failures.append(f"{what}: {type(e).__name__}")

    def as_tools(self) -> list[BaseTool]:
        return [
            StructuredTool.from_function(
                self.get_progress,
                name="get_progress",
                description="학생의 졸업요건 대비 이수 학점, 남은 학점, 미이수 필수과목을 조회한다.",
                args_schema=NoArgs,
            ),
            StructuredTool.from_function(
                self.recommend_courses,
                name="recommend_courses",
                description="다음 학기에 실제로 개설되는 과목 중 학생에게 맞는 추천 후보를 계산한다.",
                args_schema=RecommendArgs,
            ),
            StructuredTool.from_function(
                self.search_regulations,
                name="search_regulations",
                description="수강편람에서 수강신청·학사규정 내용을 검색한다.",
                args_schema=RegulationArgs,
            ),
            StructuredTool.from_function(
                self.get_credit_limit,
                name="get_credit_limit",
                description="이 학생이 다음 학기에 최대 몇 학점까지 신청할 수 있는지 성적 기준으로 계산한다.",
                args_schema=NoArgs,
            ),
            StructuredTool.from_function(
                self.get_retake_courses,
                name="get_retake_courses",
                description="이 학생이 이수한 과목 중 재수강할 수 있는 과목과 다음 학기 개설 여부를 조회한다.",
                args_schema=NoArgs,
            ),
        ]
