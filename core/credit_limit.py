"""다음 학기 최대 신청 학점 (결정적 계산, LLM 없음). 근거: 수강편람 2026-1 p6 "나. 수강신청 학점".

직전학기는 성적표의 마지막 정규학기로 본다(계절학기 제외, 휴학했으면 휴학 전 학기).
평점은 판정에만 쓰고 결과에 담지 않는다(LLM에 성적을 넘기지 않기 위해).
"""

from decimal import Decimal

from pydantic import BaseModel, Field

from core.models import FAILING_GRADES, LETTER_GRADES, ParseResult, StudentProfile

MIN_CREDITS = 6
BASE_CREDITS = 18
HIGH_CREDITS = 21
HIGH_TERM_CREDITS = Decimal(16)
HIGH_GPA = Decimal("3.5")

# 기본 한도가 다른 학과: 학과명 → (입학년도 시작, 끝, 한도)
BASE_EXCEPTIONS = {
    "컴퓨터공학과": (2017, 2020, 20),
    "소프트웨어학과": (2017, 2020, 20),
    "데이터사이언스학과": (2017, 2020, 20),
    "정보보호학과": (2016, 2020, 20),
}

QUOTE_BASE = "수강신청은 매 학기 6학점(최종학기 3학점) 이상 18학점까지 할 수 있다."
QUOTE_HIGH = "직전학기에 16학점 이상 취득하고 성적이 B+(3.5) 이상이면 21학점까지 신청할 수 있다."
QUOTE_EXTRA = "수업연한 초과자도 매 학기 6학점 이상 18학점까지 수강해야 하나"
QUOTE_EXCEPTION = "입학자는 20학점까지 신청할 수 있다."
EVIDENCE_QUERY = "수강신청 학점: 매 학기 최대 신청 가능 학점, 직전학기 성적 우수 21학점"


class CreditLimit(BaseModel):
    max_credits: int
    reason: str
    quotes: list[str] = Field(default_factory=list)  # 수강편람 원문 (검색 결과에 있을 때만 인용)

    def lines(self) -> list[str]:
        """LLM·템플릿 답변에 넘기는 요약."""
        return [
            f"이 학생의 다음 학기 최대 신청 학점: {self.max_credits}학점 (최소 {MIN_CREDITS}학점)",
            f"이유: {self.reason}",
            "주의: 학사경고, 학·석사 연계과정, 학점교류에 해당하면 한도가 다를 수 있어 학과 확인이 필요함",
        ]


def last_term_result(transcript: ParseResult) -> tuple[str, Decimal, Decimal | None] | None:
    """(직전학기, 취득 학점, 평점). P/NP는 평점에서 빼고 F는 0점으로 넣는다."""
    regular = [r for r in transcript.rows if r.season.is_regular]
    if not regular:
        return None
    last = max(regular, key=lambda r: r.sort_key)
    rows = [r for r in regular if r.sort_key == last.sort_key and not r.external]
    # 이후 계절학기에 재수강했어도 그 학기에 딴 학점은 그대로 센다
    earned = sum(
        (r.credits for r in rows if r.grade == "P" or (r.grade in LETTER_GRADES
         and r.grade not in FAILING_GRADES)), Decimal(0),
    )  # fmt: skip
    graded = [r for r in rows if r.grade in LETTER_GRADES]
    credits = sum((r.credits for r in graded), Decimal(0))
    unknown = any(r.grade_point is None and r.grade not in FAILING_GRADES for r in graded)
    if not credits or unknown:
        return last.term, earned, None
    points = sum((r.credits * (r.grade_point or Decimal(0)) for r in graded), Decimal(0))
    return last.term, earned, points / credits


def credit_limit(profile: StudentProfile, transcript: ParseResult, dept_name: str) -> CreditLimit:
    if profile.extra_semester:
        return CreditLimit(
            max_credits=BASE_CREDITS,
            reason=f"수업연한 초과자는 매 학기 {BASE_CREDITS}학점까지 신청할 수 있음",
            quotes=[QUOTE_EXTRA],
        )
    base, quotes = BASE_CREDITS, [QUOTE_BASE]
    why = f"기본 한도 {base}학점"
    if exc := BASE_EXCEPTIONS.get(dept_name):
        first, last, credits = exc
        if first <= profile.admission_year <= last:
            base, quotes = credits, [QUOTE_EXCEPTION]
            why = f"{dept_name} {profile.admission_year}학년도 입학자의 기본 한도 {base}학점"
    quotes.append(QUOTE_HIGH)
    need = f"직전학기 {HIGH_TERM_CREDITS}학점 이상 취득, 평점 {HIGH_GPA} 이상"
    result = last_term_result(transcript)
    if result is None or result[2] is None:
        reason = f"{why}. 직전학기 평점을 확인할 수 없음({need}이면 {HIGH_CREDITS}학점까지)"
        return CreditLimit(max_credits=base, reason=reason, quotes=quotes)
    term, earned, gpa = result
    if earned >= HIGH_TERM_CREDITS and gpa >= HIGH_GPA:
        reason = f"직전학기({term})에 {need} 조건을 모두 충족해 {HIGH_CREDITS}학점까지 가능"
        return CreditLimit(max_credits=HIGH_CREDITS, reason=reason, quotes=quotes)
    unmet = [
        text
        for ok, text in (
            (earned >= HIGH_TERM_CREDITS, f"취득 학점이 {HIGH_TERM_CREDITS}학점 미만"),
            (gpa >= HIGH_GPA, f"평점이 {HIGH_GPA} 미만"),
        )
        if not ok
    ]
    reason = (
        f"{why}. {HIGH_CREDITS}학점까지 늘어나는 조건({need})은 "
        f"직전학기({term}) {', '.join(unmet)}이라 충족하지 못함"
    )
    return CreditLimit(max_credits=base, reason=reason, quotes=quotes)
