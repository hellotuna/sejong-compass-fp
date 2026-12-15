"""도메인 모델 (Pydantic v2).

학생 프로필·성적 행은 `st.session_state`에만 둔다. 이 모듈의 어떤 모델도 DB에 저장하지 않는다.
근거: 수강편람(2026-1) p28(이수구분 변경), p33(재수강), p25(외부 학점), decisions 2026-12-09 "M1 범위".
"""

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, computed_field, model_validator


# ---------------------------------------------------------------- 이수구분
class CompletionType(StrEnum):
    """표준 이수구분. 원문 표기는 `core.completion.normalize_completion_type`으로 바꾼다."""

    MAJOR_REQUIRED = "전공필수"
    MAJOR_ELECTIVE = "전공선택"
    MAJOR_BASIC = "전공기초"
    COMMON_LIBERAL_REQUIRED = "공통교양필수"
    BALANCED_LIBERAL_REQUIRED = "균형교양필수"
    BASIC_LIBERAL_REQUIRED = "학문기초교양필수"
    LIBERAL_ELECTIVE = "교양선택"
    TEACHING = "교직"
    ROTC = "ROTC"
    UNKNOWN = "미상"


# ---------------------------------------------------------------- 성적
class TermSeason(StrEnum):
    FIRST = "1"
    SECOND = "2"
    SUMMER = "S"
    WINTER = "W"

    @property
    def is_regular(self) -> bool:
        return self in (TermSeason.FIRST, TermSeason.SECOND)


class Grading(StrEnum):
    GRADE = "GRADE"
    PASS_FAIL = "P/NP"


# 학점 미인정 등급 (p33: F(FA, NP, I 포함))
FAILING_GRADES = frozenset({"F", "FA", "NP", "I"})
LETTER_GRADES = ("A+", "A0", "B+", "B0", "C+", "C0", "D+", "D0", "F", "FA")
KNOWN_GRADES = frozenset({*LETTER_GRADES, "P", "NP", "I"})
# 재수강 가능: 이미 이수한 성적이 C+ 이하 (p33 1.가), P는 재수강 불가 (p33 3.바)
RETAKE_ELIGIBLE_GRADES = frozenset({"C+", "C0", "D+", "D0", "F", "FA", "NP", "I"})


class TranscriptRow(BaseModel):
    """성적표 1행. 이름·학번 등 개인 식별 정보는 담지 않는다."""

    year: int = Field(ge=1990, le=2100)
    season: TermSeason
    course_code: str = Field(min_length=1, max_length=20)
    course_name: str
    completion_type_raw: str
    completion_type: CompletionType
    area: str | None = None  # 선택영역 (교양 영역)
    credits: Decimal = Field(ge=0, le=30, decimal_places=1)
    grading: Grading
    grade: str
    grade_point: Decimal | None = None
    offering_dept_code: str | None = None
    external: bool = (
        False  # 외부 인정 학점 (교환·학점교류 등, 개설학과코드 없음 + 교과목 DB에 없음)
    )
    superseded: bool = False  # 같은 학수번호의 더 최근 성적이 있어 제외됨

    @computed_field
    @property
    def term(self) -> str:
        return f"{self.year}-{self.season.value}"

    @computed_field
    @property
    def earned(self) -> bool:
        """졸업 학점으로 인정되는 행인가. 알 수 없는 등급은 인정하지 않는다(파서가 경고)."""
        return not self.superseded and self.grade in KNOWN_GRADES - FAILING_GRADES

    @property
    def sort_key(self) -> tuple[int, int]:
        order = {TermSeason.FIRST: 1, TermSeason.SUMMER: 2, TermSeason.SECOND: 3}
        # 겨울학기는 해당 연도 2학기 다음
        return (self.year, order.get(self.season, 4))


class ParseResult(BaseModel):
    rows: list[TranscriptRow]
    warnings: list[str] = Field(default_factory=list)
    dropped_columns: list[str] = Field(
        default_factory=list
    )  # 버린 개인정보 열 이름(값은 읽지 않음)
    unmatched_codes: list[str] = Field(default_factory=list)  # 교과목 DB에 없는 학수번호

    @property
    def earned_credits(self) -> Decimal:
        return sum((r.credits for r in self.rows if r.earned), Decimal(0))


# ---------------------------------------------------------------- 학생 프로필
class StudentType(StrEnum):
    DOMESTIC_REGULAR = "국내 정규 학생"
    INTERNATIONAL = "외국인 유학생"
    EXCHANGE = "교환·방문학생"


class AdmissionType(StrEnum):
    FRESHMAN = "신입학"
    TRANSFER = "편입학"


class SecondMajorType(StrEnum):
    DOUBLE = "복수전공"
    MINOR = "부전공"
    LINKED = "연계전공"
    CONVERGENCE = "융합전공"


class SecondMajor(BaseModel):
    kind: SecondMajorType
    name: str = Field(min_length=1, max_length=100)
    dept_code: str | None = None  # departments에 있는 학과면 코드


class Certification(StrEnum):
    """졸업인증제 종류. 입학년도별 대상·개수는 졸업요건 규칙이 정한다
    (수강편람 2026-1 p15: 2022학년도 이전 영어·고전독서, 2023학년도 이후 3개 중 2개 이상, 편입생 면제)."""

    ENGLISH = "영어졸업인증"
    CLASSICS = "고전독서졸업인증"
    SW_CODING = "소프트웨어코딩졸업인증"


DEFAULT_PROGRAM_YEARS = 4


class StudentProfile(BaseModel):
    """학사 정보. 학번 전체·이름은 받지 않는다(입학년도만)."""

    student_type: StudentType
    dept_code: str
    admission_year: int = Field(ge=1990, le=2100)
    admission_type: AdmissionType = AdmissionType.FRESHMAN
    transfer_grade: int | None = Field(default=None, ge=2, le=4)
    # 다음 학기(PLANNING_DISPLAY_TERM) 학년. 상한은 학과 수업연한(4, 건축학 5) — eligibility_errors가 검사
    next_term_grade: int = Field(ge=1, le=5)
    extra_semester: bool = False  # 수업연한 초과자(초과학기생)
    second_majors: list[SecondMajor] = Field(default_factory=list)
    teacher_training: bool = False
    certifications: list[Certification] = Field(default_factory=list)  # 통과한 졸업인증

    @model_validator(mode="after")
    def _transfer_grade_only_for_transfer(self) -> "StudentProfile":
        if self.admission_type is AdmissionType.TRANSFER and self.transfer_grade is None:
            raise ValueError("편입학이면 편입 학년을 입력해야 한다")
        if self.admission_type is AdmissionType.FRESHMAN and self.transfer_grade is not None:
            raise ValueError("신입학이면 편입 학년을 비워야 한다")
        return self


class SupportScope(BaseModel):
    """지원 범위: 주전공 학과 코드 → 지원 입학년도·수업연한. 졸업요건 규칙에서 만든다(하드코딩 금지)."""

    years_by_dept: dict[str, list[int]] = Field(default_factory=dict)
    program_years_by_dept: dict[str, int] = Field(default_factory=dict)

    def supports(self, dept_code: str, admission_year: int) -> bool:
        return admission_year in self.years_by_dept.get(dept_code, [])

    def program_years(self, dept_code: str | None) -> int:
        return self.program_years_by_dept.get(dept_code or "", DEFAULT_PROGRAM_YEARS)


class Standing(BaseModel):
    """성적표로 제안하는 다음 정규학기 학년."""

    grade: int
    extra_semester: bool  # 수업연한 초과자
    completed_regular_terms: int


# ---------------------------------------------------------------- 수강편람 검색
class HandbookHit(BaseModel):
    """수강편람 검색 결과 청크 1개 (agent-spec T3 `search_regulations` 출력 항목). id가 인용 ID다."""

    id: str
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    section_path: str | None = None
    kind: str
    content: str
    score: float  # 코사인 유사도 (1 - 코사인 거리)


# ---------------------------------------------------------------- 교과목 관심 분야 검색
class CourseMatch(BaseModel):
    """관심 분야와 가까운 과목 1개 (agent-spec T4). 과목 정보는 학수번호로 `courses`에서 찾는다."""

    course_code: str
    similarity: float  # 코사인 유사도
