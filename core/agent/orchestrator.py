"""질문 1개 → 답변 1개.

`answer_question`은 LangGraph Agent(`core/agent/graph.py`)를 먼저 쓰고, 모델이 계속 실패하면
`answer_single_call`로 넘어간다. 단일 호출 방식은 도구 선택 없이 코드가 자료를 모두 준비하고 LLM을 한 번만 부른다.
LLM 결과는 코드가 검증한다: 과목은 후보 안에서만, 인용은 청크 본문에 실제로 있는 문장만,
숫자는 넘겨준 자료에 있는 값만. 통과하지 못하면 다음 모델, 그다음은 템플릿 답변이다.
"""

import logging
import re
import time
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from pydantic import BaseModel, Field

from core.agent.llm import (
    PROMPT_VERSION,
    AnswerModel,
    Intent,
    LlmAnswer,
    LlmCitation,
    LlmError,
    load_prompt,
)
from core.credit_limit import CreditLimit
from core.embedding import Embedder
from core.models import CourseMatch, HandbookHit, StudentProfile
from core.progress import (
    QUOTE_RETAKE,
    Progress,
    RetakeCandidate,
    num,
    retake_lines,
    summary_lines,
)
from core.rag import search_courses, search_handbook
from core.recommend import Candidate, make_plan, rank_by_interest

log = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 300
HANDBOOK_K = 6
PROMPT_CANDIDATES = 12
MIN_QUOTE_CHARS = 10
RETRY_WAIT_SEC = 2.0  # 같은 모델을 다시 부르기 전 대기(부른 횟수만큼 길어진다)
TEMPLATE = "template"
NOT_USED = "조회하지 않음 또는 결과 없음"

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_RECOMMEND_WORDS = ("추천", "들을까", "들으면", "뭐 들", "무슨 과목", "어떤 과목", "어떤 수업")
_LIMIT_WORDS = (
    "최대",
    "몇 학점까지",
    "까지 들",
    "까지 신청",
    "까지 수강",
    "신청 가능",
    "수강 가능",
)
_NOT_LIMIT_WORDS = ("졸업", "재수강", "학점교류", "인정")  # 다른 규정의 최대 학점
# "재수강"과 함께 있으면 규정이 아니라 본인 과목을 묻는 말
_MY_RETAKE_WORDS = ("내가", "이수한", "들은", "가능한 과목", "가능한 수업", "할 수 있는 과목", "할 수 있는 수업", "할 만한", "어떤 과목", "무슨 과목")  # fmt: skip
_PROGRESS_WORDS = ("남은 학점", "남았", "몇 학점 들", "이수 현황", "학업현황", "졸업까지")


class Citation(BaseModel):
    chunk_id: str
    page_start: int
    page_end: int
    section_path: str | None = None
    quote: str


class CourseCard(BaseModel):
    candidate: Candidate
    reason: str


class Answer(BaseModel):
    intent: Intent
    text: str
    cards: list[CourseCard] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    retakes: list[RetakeCandidate] = Field(default_factory=list)  # 화면에 표로 보여 줄 재수강 과목
    missing_evidence: bool = False  # 규정 근거를 찾지 못한 답변
    tools: list[str] = Field(
        default_factory=list
    )  # Agent가 부른 도구(화면 표시용). 단일 호출이면 빈 목록
    model: str  # 답변을 만든 모델 이름 또는 'template'
    prompt_version: str = PROMPT_VERSION
    failures: list[str] = Field(default_factory=list)  # 실패한 모델과 이유 (키·요청 내용 없음)


class Turn(BaseModel):
    question: str
    answer: str


class InvalidAnswer(ValueError):
    pass


class QueryCache:
    """같은 질문의 임베딩을 한 번만 부른다(수강편람·과목 검색이 함께 쓴다)."""

    def __init__(self, embedder: Embedder):
        self._embedder = embedder
        self.model = embedder.model
        self.dim = embedder.dim
        self._vectors: dict[str, list[float]] = {}

    def embed_query(self, text: str) -> list[float]:
        if text not in self._vectors:
            self._vectors[text] = self._embedder.embed_query(text)
        return self._vectors[text]

    def embed_documents(self, texts: Sequence[str], titles=None) -> list[list[float]]:
        return self._embedder.embed_documents(texts, titles)


def guess_intent(question: str) -> Intent:
    """LLM 없이 답할 때 쓰는 키워드 분류."""
    if any(w in question for w in _RECOMMEND_WORDS):
        return Intent.RECOMMEND
    if any(w in question for w in _PROGRESS_WORDS):
        return Intent.PROGRESS
    return Intent.REGULATION


def asks_credit_limit(question: str) -> bool:
    """다음 학기 최대 신청 학점을 묻는가 (Agent가 실패했을 때 쓰는 키워드 판정)."""
    return (
        "학점" in question
        and any(w in question for w in _LIMIT_WORDS)
        and not any(w in question for w in _NOT_LIMIT_WORDS)
    )


def asks_my_retakes(question: str) -> bool:
    return "재수강" in question and any(w in question for w in _MY_RETAKE_WORDS)


def student_section(profile: StudentProfile, dept_name: str, display_term: str) -> str:
    return (
        f"[학생]\n{dept_name}, {profile.admission_year}학년도 입학({profile.admission_type.value}), "
        f"다음 학기({display_term}) {profile.next_term_grade}학년"
    )


def history_section(history: Sequence[Turn]) -> str:
    return "[이전 대화]\n" + "\n".join(f"학생: {t.question}\n상담: {t.answer}" for t in history)


def build_prompt(
    question: str,
    profile: StudentProfile,
    progress: Progress | None,
    candidates: Sequence[Candidate],
    hits: Sequence[HandbookHit],
    history: Sequence[Turn],
    *,
    dept_name: str,
    display_term: str,
    credit_limit: CreditLimit | None = None,
    retakes: Sequence[RetakeCandidate] | None = None,
) -> str:
    """LLM에 넘기는 자료. 성적 원본 행은 넣지 않고 요약만 넣는다."""
    cand_lines = [
        f"{i}. {c.course_code} {c.name} | {c.completion_type.value} {num(c.credits)}학점"
        f" | 이유: {'; '.join(c.reasons) or '-'}"
        + (f" | 주의: {'; '.join(c.cautions)}" if c.cautions else "")
        + (f" | 개요: {c.overview}" if c.overview else "")
        for i, c in enumerate(candidates, 1)
    ]
    chunks = [f"<청크 id={h.id} 쪽={h.page_start}>\n{h.content}\n</청크>" for h in hits]
    parts = [
        student_section(profile, dept_name, display_term),
        "[학업현황]\n" + ("\n".join(summary_lines(progress)) if progress else NOT_USED),
        "[최대 신청 학점]\n" + ("\n".join(credit_limit.lines()) if credit_limit else NOT_USED),
        "[재수강 가능 과목]\n"
        + ("\n".join(retake_lines(retakes)) if retakes is not None else NOT_USED),
        "[추천 후보] (우선순위 순)\n" + ("\n".join(cand_lines) or NOT_USED),
        "[수강편람]\n" + ("\n".join(chunks) or NOT_USED),
    ]
    if history:
        parts.append(history_section(history))
    parts.append(f"[학생 질문]\n{question}")
    return "\n\n".join(parts)


def _squash(text: str) -> str:
    return "".join(text.split())


def check_citations(raw: LlmAnswer, hits: Iterable[HandbookHit]) -> list[Citation]:
    """검색된 청크 본문에 실제로 있는 인용만 남긴다(공백 차이는 무시)."""
    by_id = {h.id: h for h in hits}
    out: list[Citation] = []
    for c in raw.citations:
        hit = by_id.get(c.chunk_id.strip())
        quote = _squash(c.quote)
        if hit is None or len(quote) < MIN_QUOTE_CHARS or quote not in _squash(hit.content):
            continue
        out.append(
            Citation(
                chunk_id=hit.id,
                page_start=hit.page_start,
                page_end=hit.page_end,
                section_path=hit.section_path,
                quote=" ".join(c.quote.split()),
            )
        )
    return out


def quote_citations(quotes: Iterable[str], hits: Iterable[HandbookHit]) -> list[Citation]:
    """코드가 계산한 결과의 근거 문장. 검색된 원문에 실제로 있을 때만 인용한다."""
    hits = list(hits)
    return [
        next(c for c in found)
        for q in quotes
        if (
            found := check_citations(
                LlmAnswer(
                    intent=Intent.REGULATION,
                    answer="-",
                    recommendations=[],
                    citations=[LlmCitation(chunk_id=h.id, quote=q) for h in hits],
                ),
                hits,
            )
        )
    ]


def unknown_numbers(text: str, source: str) -> set[str]:
    """source에 없는 숫자. '3.0'과 '3'은 같은 값으로 본다."""

    def values(s: str) -> set[float]:
        return {float(n) for n in _NUMBER.findall(s)}

    known = values(source)
    return {n for n in _NUMBER.findall(text) if float(n) not in known}


def validate(
    raw: LlmAnswer,
    prompt: str,
    candidates: Sequence[Candidate],
    hits: Sequence[HandbookHit],
    credit_limit: CreditLimit | None = None,
    retakes: Sequence[RetakeCandidate] | None = None,
) -> Answer:
    """LLM 결과를 화면용 답변으로 바꾼다. 믿을 수 없으면 InvalidAnswer."""
    if unknown := unknown_numbers(raw.answer, prompt):
        raise InvalidAnswer(f"자료에 없는 숫자 {len(unknown)}개")
    if credit_limit and str(credit_limit.max_credits) not in _NUMBER.findall(raw.answer):
        raise InvalidAnswer("계산한 최대 신청 학점이 답변에 없음")
    # 코드가 성적표로 계산한 답이면 근거 문장도 코드가 붙인다
    quotes = list(credit_limit.quotes) if credit_limit else []
    if retakes is not None:
        quotes.append(QUOTE_RETAKE)
    cards: list[CourseCard] = []
    citations: list[Citation] = []
    text = raw.answer
    missing = False
    if raw.intent is Intent.MIXED and not hits:
        # 규정을 찾지 않았는데 MIXED면 '현황+추천' 질문을 잘못 분류한 것이다
        intent = Intent.RECOMMEND if raw.recommendations else Intent.PROGRESS
        raw = raw.model_copy(update={"intent": intent})
    if raw.intent in (Intent.RECOMMEND, Intent.MIXED):
        reasons = {r.course_code.strip(): r.reason for r in raw.recommendations}
        chosen = [c for c in candidates if c.course_code in reasons]  # 코드가 정한 순서
        cards = [
            CourseCard(
                candidate=c,
                reason=""
                if unknown_numbers(reasons[c.course_code], prompt)
                else reasons[c.course_code],
            )
            for c in make_plan(chosen)
        ]
        if not cards and (raw.recommendations or (raw.intent is Intent.RECOMMEND and candidates)):
            raise InvalidAnswer("후보에 없는 과목만 추천")
    if raw.intent in (Intent.REGULATION, Intent.MIXED):
        citations = check_citations(raw, hits)
        if raw.citations and not citations and not quotes:
            raise InvalidAnswer("수강편람에 없는 인용")
        if not citations and not quotes:
            # 근거 없는 규정 답변은 내보내지 않는다
            text, missing = NO_EVIDENCE, True
    if quotes:
        own = quote_citations(quotes, hits)
        shown = [_squash(c.quote) for c in own]
        citations = own + [
            c
            for c in citations
            if not any(_squash(c.quote) in s or s in _squash(c.quote) for s in shown)
        ]
    return Answer(
        intent=raw.intent,
        text=text,
        cards=cards,
        citations=citations,
        retakes=list(retakes or []),
        missing_evidence=missing,
        model="",
    )


NO_EVIDENCE = (
    "수강편람에서 이 질문의 근거를 찾지 못했습니다. 학과 사무실이나 학교 공지에서 확인해 주세요."
)


def template_answer(
    question: str,
    progress: Progress,
    candidates: Sequence[Candidate],
    hits: Sequence[HandbookHit],
) -> Answer:
    """LLM 없이 코드 계산·검색 결과만으로 만드는 답변."""
    intent = guess_intent(question)
    if asks_my_retakes(question):
        return Answer(
            intent=Intent.REGULATION,
            text="\n".join(f"- {x}" for x in retake_lines(progress.retakes)),
            citations=quote_citations([QUOTE_RETAKE], hits),
            retakes=progress.retakes,
            model=TEMPLATE,
        )
    limit = progress.credit_limit if asks_credit_limit(question) else None
    if limit and intent is not Intent.RECOMMEND:
        return Answer(
            intent=Intent.REGULATION,
            text="\n".join(f"- {x}" for x in limit.lines()),
            citations=quote_citations(limit.quotes, hits),
            model=TEMPLATE,
        )
    if intent is Intent.RECOMMEND:
        cards = [CourseCard(candidate=c, reason="") for c in make_plan(candidates)]
        text = (
            "졸업요건에 필요한 정도와 관심 분야를 기준으로, 시간이 겹치지 않게 고른 과목입니다."
            if cards
            else "조건에 맞는 개설 과목을 찾지 못했습니다."
        )
        return Answer(intent=intent, text=text, cards=cards, model=TEMPLATE)
    if intent is Intent.PROGRESS:
        text = "현재 이수 현황입니다.\n\n" + "\n".join(f"- {x}" for x in summary_lines(progress))
        return Answer(intent=intent, text=text, model=TEMPLATE)
    if not hits:
        return Answer(intent=intent, text=NO_EVIDENCE, model=TEMPLATE)
    return Answer(
        intent=intent,
        text="AI 설명을 만들지 못해, 질문과 가장 가까운 수강편람 내용을 그대로 보여 드립니다.",
        citations=[
            Citation(
                chunk_id=h.id,
                page_start=h.page_start,
                page_end=h.page_end,
                section_path=h.section_path,
                quote=h.content,
            )
            for h in hits[:2]
        ],
        model=TEMPLATE,
    )


def answer_question(
    question: str,
    *,
    selector: Any | None = None,
    on_step: Callable[[str], None] | None = None,
    **kw: Any,
) -> Answer:
    """Agent → 단일 호출 → 템플릿 순서로 답한다. 나머지 인자는 `answer_single_call`과 같다."""
    from core.agent.graph import AgentError, run_agent
    from core.agent.tools import Toolbox

    question = question.strip()[:MAX_QUESTION_CHARS]
    embedder, llm, models = kw["embedder"], kw["llm"], kw["models"]
    if embedder is not None:
        embedder = kw["embedder"] = QueryCache(embedder)  # 두 방식이 질문 임베딩을 함께 쓴다
    if selector is None or llm is None:
        return answer_single_call(question, **kw)
    toolbox = Toolbox(
        progress=kw["progress"],
        candidates=kw["candidates"],
        index=kw["index"],
        embedder=embedder,
        handbook_id=kw["handbook_id"],
    )
    try:
        return run_agent(
            question,
            toolbox=toolbox,
            selector=selector,
            llm=llm,
            models=models,
            profile=kw["profile"],
            dept_name=kw["dept_name"],
            display_term=kw["display_term"],
            history=kw.get("history", ()),
            on_step=on_step,
        )
    except AgentError as e:
        failures = e.failures
    except Exception as e:  # 그래프 자체 오류도 상담을 멈추지 않는다
        log.warning("Agent 오류: %s", type(e).__name__)
        failures = [f"Agent: {type(e).__name__}"]
    if on_step:
        on_step("↩️ 단일 호출 방식으로 다시 시도")
    kw["models"] = models[1:3] or models
    result = answer_single_call(question, **kw)
    return result.model_copy(update={"failures": failures + result.failures})


def answer_single_call(
    question: str,
    *,
    profile: StudentProfile,
    progress: Progress,
    candidates: Sequence[Candidate],
    index: Any,
    embedder: Embedder | None,
    llm: AnswerModel | None,
    models: Sequence[str],
    handbook_id: str,
    dept_name: str,
    display_term: str,
    history: Sequence[Turn] = (),
) -> Answer:
    """`index`는 수강편람·과목 벡터 검색을 하는 Repo. `models`는 시도할 순서(같은 모델을 두 번 넣으면 재시도)."""
    question = question.strip()[:MAX_QUESTION_CHARS]
    failures: list[str] = []
    hits: list[HandbookHit] = []
    matches: list[CourseMatch] = []
    if embedder is not None:
        query = embedder if isinstance(embedder, QueryCache) else QueryCache(embedder)
        try:
            hits = search_handbook(index, query, question, handbook_id=handbook_id, k=HANDBOOK_K)
            codes = [c.course_code for c in candidates]
            matches = search_courses(index, query, question, k=50, restrict_to=codes)
        except Exception as e:  # 임베딩 한도·네트워크: 검색 없이 계속한다
            log.warning("검색 실패: %s", type(e).__name__)
            failures.append(f"검색: {type(e).__name__}")
    ranked = rank_by_interest(candidates, matches)[:PROMPT_CANDIDATES]
    limit = progress.credit_limit if asks_credit_limit(question) else None
    retakes = progress.retakes if asks_my_retakes(question) else None
    if llm is not None:
        prompt = build_prompt(
            question,
            profile,
            progress,
            ranked,
            hits,
            history,
            dept_name=dept_name,
            display_term=display_term,
            credit_limit=limit,
            retakes=retakes,
        )
        system = load_prompt()
        for i, model in enumerate(models):
            if model in models[:i]:
                time.sleep(RETRY_WAIT_SEC * list(models[:i]).count(model))
            try:
                result = validate(
                    llm.generate(model, system, prompt), prompt, ranked, hits, limit, retakes
                )
            except (LlmError, InvalidAnswer) as e:
                log.warning("답변 생성 실패(%s): %s", model, e)
                failures.append(f"{model}: {e}")
                continue
            return result.model_copy(update={"model": model, "failures": failures})
    result = template_answer(question, progress, ranked, hits)
    return result.model_copy(update={"failures": failures})
