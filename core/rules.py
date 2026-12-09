"""졸업요건 규칙 (data/rules/*.json → fp_graduation_rules).

입학년도마다 교양 체계(중핵 / 교양필수)와 학과명이 달라 이름이 고정된 필드 대신 범용 버킷으로 표현한다.
모든 값에는 근거(수강편람 쪽 또는 공식 URL)를 단다. 검수 기록(`verified_by`)이 없는 규칙은 적재하지 않는다.
수강편람·학교 홈페이지로 확정하지 못한 항목은 `user_checks`에 남겨 화면에 "별도 확인 필요"로 보여 준다.
결정: decisions 2026-12-09 "졸업요건 규칙(M1-3) 범위", 2026-12-10 "규칙 검수 위임·별도 확인 항목".
"""

import json
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from core.models import (
    AdmissionType,
    Certification,
    CompletionType,
    SecondMajorType,
    SupportScope,
)

RULES_DIR = Path(__file__).resolve().parents[1] / "data" / "rules"


class SourceRef(BaseModel):
    """근거. 수강편람 쪽(page) 또는 공식 홈페이지·DB 등(url) 중 하나 이상."""

    page: int | None = Field(default=None, ge=1)
    url: str | None = None
    retrieved: date | None = None
    note: str = ""

    @model_validator(mode="after")
    def _page_or_url(self) -> "SourceRef":
        if self.page is None and not self.url:
            raise ValueError("근거에는 수강편람 쪽(page) 또는 url이 있어야 한다")
        return self


class CourseRef(BaseModel):
    """반드시 이수해야 하는 과목. 학수번호는 DB와 대조해 검수 시 채운다."""

    name: str
    course_code: str | None = None
    credits: Decimal | None = None
    when: str | None = None  # 지정 이수 시기 "1-1", "2~4학년" 등 (원문)
    alt_names: list[str] = Field(default_factory=list)  # 동일과목·변경 전 과목명 (p29·p33)
    alt_codes: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)


class AreaChoice(BaseModel):
    """영역 선택 규칙 (예: 균형교양 — 소속 계열과 다른 3개 영역에서 9학점)."""

    min_areas: int = Field(ge=1)
    excluded_areas: list[str] = Field(default_factory=list)  # 소속 계열이라 제외되는 영역
    areas: dict[str, list[str]] = Field(default_factory=dict)  # 영역 → 과목명


class CourseListPolicy(StrEnum):
    """버킷의 `required_courses`를 어떻게 판정하는가."""

    ALL = "all"  # 목록의 과목을 모두 이수해야 한다 (교양필수·지정과목, p30 7.가 전공필수)
    REFERENCE = "reference"  # 교과과정상 지정 과목(안내·추천용). 충족은 최소 학점으로만 판정 (p30 7.나 경과조치 등)


class Bucket(BaseModel):
    key: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    label: str
    min_credits: Decimal = Field(ge=0)
    completion_types: list[CompletionType]  # 이 버킷에 합산되는 표준 이수구분
    required_courses: list[CourseRef] = Field(default_factory=list)
    # 과목 일치는 이수구분과 무관하게 과목명·동일과목명·학수번호로 본다 (p30 6.다: 이수구분이 바뀌어도 지정과목 인정)
    course_policy: CourseListPolicy = CourseListPolicy.ALL
    area_choice: AreaChoice | None = None
    sources: list[SourceRef] = Field(min_length=1)


class SecondMajorRule(BaseModel):
    """다전공 시 주전공·다전공 이수 학점 (수강편람 기준)."""

    kind: SecondMajorType
    primary_min_credits: dict[str, Decimal] = Field(
        default_factory=dict
    )  # 주전공 버킷 key → 최소 학점
    second_min_credits: dict[str, Decimal] = Field(
        default_factory=dict
    )  # 다전공 쪽 (전필·전선·합계 등)
    notes: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(min_length=1)


class RecognitionKind(StrEnum):
    MAJOR_DEPT = "전공 인정 학과"  # 다른 학과 과목도 전공학점 (예: p32 노.)
    COLLEGE_OTHER_DEPT = "단과대학 내 타 학과 전공 → 전공선택"  # p9 자), p31 마.
    DESIGNATED_OTHER_DEPT = "학과 지정 타 학과 과목 → 전공선택"  # p9 마., p10~13 목록
    SAME_TRACK_LIMIT = "동일계열 타 학과 과목 → 전공선택(학점 한도)"  # p9 마.3)바)


class Recognition(BaseModel):
    """앞으로 들을 과목이 어느 이수구분으로 인정되는지 (추천 M4용). 기이수 과목은 성적표 이수구분을 그대로 쓴다."""

    kind: RecognitionKind
    college: str | None = None
    dept_codes: list[str] = Field(default_factory=list)
    max_credits: Decimal | None = None
    note: str = ""
    sources: list[SourceRef] = Field(min_length=1)


class UserCheck(BaseModel):
    """수강편람·학교 홈페이지에서 찾지 못해 학생이 직접 확인해야 하는 항목. 화면에 "별도 확인 필요"로 보여 준다.

    `sources`에는 찾아본 곳(편람 쪽·URL)을 남긴다. 계산은 이 항목을 빼고(학점 기준 등) 한다.
    """

    key: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")  # 규칙 안에서 유일
    bucket: str | None = None  # 관련 버킷 key (규칙 전체에 관한 것이면 None)
    message: str = Field(min_length=1)  # 학생에게 보여 줄 문장
    sources: list[SourceRef] = Field(min_length=1)


class GraduationRule(BaseModel):
    id: str = Field(pattern=r"^[A-Z]+-\d{4}$")  # 'AIDS-2026'
    dept_code: str  # 이 규칙을 쓰는 주전공 학과 코드 (수강편람 학과명 기준, 입학년도에 고정)
    dept_name: str  # 수강편람 표기
    college: str
    track: str  # 계열 (균형교양 제외 영역·학문기초 판정용, 예: '인공지능융합')
    admission_from: int
    admission_to: int
    program_years: int = Field(ge=4, le=5)
    total_credits: Decimal = Field(gt=0)
    major_dept_codes: list[str] = Field(min_length=1)  # 전공으로 인정되는 개설학과 코드
    buckets: list[Bucket] = Field(min_length=1)
    second_majors: list[SecondMajorRule] = Field(default_factory=list)
    recognitions: list[Recognition] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=lambda: list(Certification))
    certifications_required: int = Field(default=2, ge=0)
    # 졸업인증제를 면제받는 입학 구분 (p15: 편입생 면제)
    certifications_exempt_admission: list[AdmissionType] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    user_checks: list[UserCheck] = Field(default_factory=list)
    handbook_id: str  # 'HANDBOOK-2026-1' (실제 원본 학기)
    rule_version: str
    verified_by: str | None = None
    sources: list[SourceRef] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> "GraduationRule":
        if self.admission_from > self.admission_to:
            raise ValueError("admission_from > admission_to")
        keys = [b.key for b in self.buckets]
        if len(keys) != len(set(keys)):
            raise ValueError(f"버킷 key 중복: {keys}")
        for sm in self.second_majors:
            if unknown := set(sm.primary_min_credits) - set(keys):
                raise ValueError(f"다전공 규칙이 없는 버킷을 가리킴: {sorted(unknown)}")
        check_keys = [c.key for c in self.user_checks]
        if len(check_keys) != len(set(check_keys)):
            raise ValueError(f"user_checks key 중복: {check_keys}")
        for c in self.user_checks:
            if c.bucket is not None and c.bucket not in keys:
                raise ValueError(f"user_checks {c.key}가 없는 버킷을 가리킴: {c.bucket}")
        if sum(b.min_credits for b in self.buckets) > self.total_credits:
            raise ValueError("버킷 최소 학점 합이 졸업학점보다 크다")
        if self.certifications_required > len(self.certifications):
            raise ValueError("certifications_required가 인증 종류 수보다 크다")
        return self

    @property
    def years(self) -> list[int]:
        return list(range(self.admission_from, self.admission_to + 1))

    @property
    def source_pages(self) -> list[int]:
        """규칙 안의 모든 수강편람 쪽 (fp_graduation_rules.source_pages)."""
        refs: list[SourceRef] = list(self.sources)
        for b in self.buckets:
            refs += b.sources
            for c in b.required_courses:
                refs += c.sources
        for sm in self.second_majors:
            refs += sm.sources
        for rc in self.recognitions:
            refs += rc.sources
        for uc in self.user_checks:
            refs += uc.sources
        return sorted({r.page for r in refs if r.page is not None})


class RuleSetError(ValueError):
    pass


def load_rule_files(directory: Path = RULES_DIR) -> list[GraduationRule]:
    """JSON 규칙을 모두 읽어 검증한다. 같은 학과의 입학년도 범위가 겹치면 실패."""
    rules = []
    for path in sorted(directory.glob("*.json")):
        rule = GraduationRule.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if path.stem != rule.id:
            raise RuleSetError(f"{path.name}: 파일명과 id({rule.id})가 다르다")
        rules.append(rule)
    check_rule_set(rules)
    return rules


def check_rule_set(rules: Iterable[GraduationRule]) -> None:
    seen: dict[tuple[str, int], str] = {}
    ids: set[str] = set()
    for r in rules:
        if r.id in ids:
            raise RuleSetError(f"규칙 id 중복: {r.id}")
        ids.add(r.id)
        for y in r.years:
            if (r.dept_code, y) in seen:
                raise RuleSetError(
                    f"{r.dept_code} {y}학년도 규칙 중복: {seen[(r.dept_code, y)]}, {r.id}"
                )
            seen[(r.dept_code, y)] = r.id


def scope_from_rules(rules: Iterable[GraduationRule]) -> SupportScope:
    years: dict[str, set[int]] = {}
    program: dict[str, int] = {}
    for r in rules:
        years.setdefault(r.dept_code, set()).update(r.years)
        program[r.dept_code] = r.program_years
    return SupportScope(
        years_by_dept={d: sorted(ys) for d, ys in years.items()},
        program_years_by_dept=program,
    )


def to_db_row(rule: GraduationRule) -> dict:
    """fp_graduation_rules 행 (sql/fp_0002_graduation_rules.sql)."""
    return {
        "id": rule.id,
        "dept_code": rule.dept_code,
        "admission_from": rule.admission_from,
        "admission_to": rule.admission_to,
        "program_years": rule.program_years,
        "rule": rule.model_dump(mode="json"),
        "source_pages": rule.source_pages,
        "handbook_id": rule.handbook_id,
        "verified_by": rule.verified_by,
        "rule_version": rule.rule_version,
    }


def scope_from_rows(rows: Iterable[dict]) -> SupportScope:
    """fp_graduation_rules 조회 결과(id, dept_code, admission_from/to, program_years) → 지원 범위."""
    years: dict[str, set[int]] = {}
    program: dict[str, int] = {}
    for r in rows:
        years.setdefault(r["dept_code"], set()).update(
            range(int(r["admission_from"]), int(r["admission_to"]) + 1)
        )
        program[r["dept_code"]] = int(r["program_years"])
    return SupportScope(
        years_by_dept={d: sorted(ys) for d, ys in years.items()},
        program_years_by_dept=program,
    )
