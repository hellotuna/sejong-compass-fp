"""졸업요건 대비 학업현황 (결정적 계산, LLM 없음).

학점 합산·잔여 학점·필수과목 이수 여부는 모두 여기서 정한다. 다전공 학점은 계산하지 않고 안내만 한다
(decisions 2026-12-16 "시연 범위").
"""

from collections.abc import Collection, Iterable, Sequence
from decimal import Decimal

from pydantic import BaseModel, Field

from core.credit_limit import CreditLimit, credit_limit
from core.models import (
    RETAKE_ELIGIBLE_GRADES,
    CompletionType,
    ParseResult,
    StudentProfile,
    TranscriptRow,
)
from core.rules import Bucket, CourseListPolicy, CourseRef, GraduationRule

ZERO = Decimal(0)
QUOTE_RETAKE = (
    "이미 이수한 과목의 성적이 C+ 이하인 동일과목에 한하여 재수강할 수 있다."  # 수강편람 p33
)
RETAKE_QUERY = "재수강할 수 있는 과목의 성적 기준 C+ 이하 동일과목, 학기당 재수강 과목 수"


class RequiredCourse(BaseModel):
    name: str
    course_code: str | None = None
    credits: Decimal | None = None
    when: str | None = None
    mandatory: bool  # True: 반드시 이수, False: 교과과정상 안내용 목록


class BucketProgress(BaseModel):
    key: str
    label: str
    required: Decimal
    earned: Decimal
    missing_courses: list[RequiredCourse] = Field(default_factory=list)
    areas_required: int = 0
    areas_done: list[str] = Field(default_factory=list)
    areas_open: list[str] = Field(default_factory=list)  # 아직 이수하지 않은, 인정되는 영역
    checks: list[str] = Field(default_factory=list)  # 별도 확인 필요

    @property
    def remaining(self) -> Decimal:
        return max(self.required - self.earned, ZERO)

    @property
    def areas_remaining(self) -> int:
        return max(self.areas_required - len(self.areas_done), 0)

    @property
    def done(self) -> bool:
        return (
            self.remaining == 0
            and self.areas_remaining == 0
            and not any(c.mandatory for c in self.missing_courses)
        )


class RetakeCandidate(BaseModel):
    course_code: str
    course_name: str
    term: str
    grade: str
    credits: Decimal
    offered: bool | None = None  # 다음 학기에 같은 학수번호·과목명으로 개설되는가 (None: 확인 전)


class Progress(BaseModel):
    rule_id: str
    handbook_pages: list[int]
    total_required: Decimal
    total_earned: Decimal
    buckets: list[BucketProgress]
    other_earned: Decimal  # 졸업요건 버킷에 들어가지 않는 인정 학점 (교양선택 등)
    retakes: list[RetakeCandidate] = Field(default_factory=list)
    certifications_passed: list[str] = Field(default_factory=list)
    certifications_required: int = 0
    notices: list[str] = Field(default_factory=list)
    credit_limit: CreditLimit | None = None  # 다음 학기 최대 신청 학점

    @property
    def total_remaining(self) -> Decimal:
        return max(self.total_required - self.total_earned, ZERO)

    def bucket(self, key: str) -> BucketProgress | None:
        return next((b for b in self.buckets if b.key == key), None)


def name_key(name: str) -> str:
    return "".join(name.split()).casefold()


def matches_course(ref: CourseRef, code: str, name: str) -> bool:
    """필수과목과 같은 과목인가. 이수구분과 무관하게 학수번호·과목명·동일과목으로 본다."""
    if code and code in {ref.course_code, *ref.alt_codes}:
        return True
    return name_key(name) in {name_key(n) for n in (ref.name, *ref.alt_names)}


def _area_of(bucket: Bucket, row: TranscriptRow) -> str | None:
    """규칙의 영역 표에 있는 과목이면 그 영역, 없으면 성적표의 선택영역."""
    for area, names in bucket.area_choice.areas.items():
        if name_key(row.course_name) in {name_key(n) for n in names}:
            return area
    return row.area


def _bucket_progress(rule: GraduationRule, b: Bucket, earned: list[TranscriptRow]):
    rows = [r for r in earned if r.completion_type in b.completion_types]
    out = BucketProgress(
        key=b.key,
        label=b.label,
        required=b.min_credits,
        earned=ZERO,
        checks=[c.message for c in rule.user_checks if c.bucket == b.key],
    )
    if b.area_choice:
        choice = b.area_choice
        rows = [r for r in rows if _area_of(b, r) not in choice.excluded_areas]
        allowed = [a for a in choice.areas if a not in choice.excluded_areas]
        done = {_area_of(b, r) for r in rows} - {None}
        out.areas_required = choice.min_areas
        out.areas_done = sorted(done)
        out.areas_open = [a for a in allowed if a not in done]
    out.earned = sum((r.credits for r in rows), ZERO)
    mandatory = b.course_policy is CourseListPolicy.ALL
    out.missing_courses = [
        RequiredCourse(
            name=c.name,
            course_code=c.course_code,
            credits=c.credits,
            when=c.when,
            mandatory=mandatory,
        )
        for c in b.required_courses
        if not any(matches_course(c, r.course_code, r.course_name) for r in earned)
    ]
    return out


def analyze(rule: GraduationRule, profile: StudentProfile, transcript: ParseResult) -> Progress:
    earned = [r for r in transcript.rows if r.earned]
    counted = {t for b in rule.buckets for t in b.completion_types}
    notices = [c.message for c in rule.user_checks if c.bucket is None]
    if profile.second_majors:
        kinds = ", ".join(m.kind.value for m in profile.second_majors)
        notices.insert(
            0,
            f"{kinds} 학점은 계산하지 않았습니다. 아래는 주전공(단일전공) 기준이며, "
            "다전공을 하면 주전공 필요 학점이 달라질 수 있으니 학과 사무실에서 확인하세요.",
        )
    if unknown := [r for r in earned if r.completion_type is CompletionType.UNKNOWN]:
        notices.append(f"이수구분을 알 수 없는 {len(unknown)}과목은 총 이수 학점에만 더했습니다.")
    exempt = profile.admission_type in rule.certifications_exempt_admission
    return Progress(
        rule_id=rule.id,
        handbook_pages=rule.source_pages,
        total_required=rule.total_credits,
        total_earned=transcript.earned_credits,
        buckets=[_bucket_progress(rule, b, earned) for b in rule.buckets],
        other_earned=sum((r.credits for r in earned if r.completion_type not in counted), ZERO),
        retakes=[
            RetakeCandidate(
                course_code=r.course_code,
                course_name=r.course_name,
                term=r.term,
                grade=r.grade,
                credits=r.credits,
            )
            for r in transcript.rows
            if not r.superseded and not r.external and r.grade in RETAKE_ELIGIBLE_GRADES
        ],
        certifications_passed=[c.value for c in profile.certifications if c in rule.certifications],
        certifications_required=0 if exempt else rule.certifications_required,
        notices=notices,
        credit_limit=credit_limit(profile, transcript, rule.dept_name),
    )


def check_retake_offerings(
    p: Progress, offered_codes: Collection[str], offered_names: Iterable[str]
) -> Progress:
    """재수강 후보가 다음 학기에 개설되는지 표시한다."""
    names = {name_key(n) for n in offered_names}
    return p.model_copy(
        update={
            "retakes": [
                r.model_copy(
                    update={
                        "offered": r.course_code in offered_codes
                        or name_key(r.course_name) in names
                    }
                )
                for r in p.retakes
            ]
        }
    )


def retake_lines(retakes: Sequence[RetakeCandidate]) -> list[str]:
    """LLM·템플릿 답변에 넘기는 재수강 가능 과목. 등급은 넣지 않는다(화면 표에만 표시)."""
    if not retakes:
        return ["성적 기준(C+ 이하)으로 재수강할 수 있는 과목이 없음"]
    status = {True: "다음 학기 개설", False: "같은 이름의 개설 과목 없음(동일과목 확인 필요)"}
    return [f"성적 기준(C+ 이하)으로 재수강할 수 있는 과목 {len(retakes)}개"] + [
        r.course_name + (f": {status[r.offered]}" if r.offered is not None else "") for r in retakes
    ]


def num(value: Decimal) -> str:
    """3.0 → '3', 2.5 → '2.5'"""
    return f"{value.normalize():f}"


def summary_lines(p: Progress) -> list[str]:
    """LLM·템플릿 답변에 넘기는 요약. 성적 원본 행·등급은 넣지 않는다."""
    lines = [
        f"총 이수 {num(p.total_earned)}학점 / 졸업 {num(p.total_required)}학점, "
        f"남은 학점 {num(p.total_remaining)}학점"
    ]
    for b in p.buckets:
        line = f"{b.label}: {num(b.earned)}/{num(b.required)}학점, 남은 학점 {num(b.remaining)}"
        if b.areas_remaining:
            line += f", 영역 {b.areas_remaining}개 더 필요(가능: {', '.join(b.areas_open)})"
        if must := [c.name for c in b.missing_courses if c.mandatory]:
            line += f", 미이수 필수과목: {', '.join(must)}"
        lines.append(line)
    if p.certifications_required:
        lines.append(
            f"졸업인증: {len(p.certifications_passed)}개 통과 / {p.certifications_required}개 필요"
        )
    return lines
