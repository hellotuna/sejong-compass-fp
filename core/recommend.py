"""다음 학기 추천 후보와 우선순위 (결정적 계산, LLM 없음).

후보는 조회 학기(PLANNING_DATA_TERM)에 실제로 개설된 강좌뿐이다. 이미 이수한 과목과 학년이 맞지 않는
선택과목은 빼고, 졸업요건에 필요한 정도와 관심 분야 유사도로 점수를 매긴다.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from core.completion import normalize_completion_type
from core.models import CompletionType, CourseMatch, ParseResult, StudentProfile
from core.progress import Progress, matches_course, name_key, num
from core.rules import Bucket, GraduationRule

MAX_CREDITS = Decimal(18)  # 한 학기 신청 상한 (수강편람 p6)
MAX_PICKS = 6
OVERVIEW_CHARS = 180

MAJOR_TYPES = frozenset(
    {
        CompletionType.MAJOR_REQUIRED,
        CompletionType.MAJOR_ELECTIVE,
        CompletionType.MAJOR_BASIC,
    }
)
OFFERING_COLUMNS = (
    "course_code",
    "dept_code",
    "section",
    "completion_type",
    "grade_year",
    "credits",
    "cyber_type",
    "language",
    "liberal_domain",
    "schedule",
    "schedule_raw",
    "professor",
    "notes",
)

# 우선순위 점수
P_MANDATORY = 50  # 미이수 필수과목
P_LISTED = 30  # 교과과정상 안내된 과목(전공필수 등), 해당 구분 학점이 남음
P_BUCKET = 15  # 남은 학점이 있는 구분
P_GRADE = 10  # 다음 학기 학년 과목
P_INTEREST = 40  # 관심 분야 유사도(후보 안에서 0~1로 환산) 배점
P_PREREQ = -45  # 선수과목 미이수


class Section(BaseModel):
    section: str
    schedule_text: str
    professor: str | None = None
    language: str | None = None
    cyber: str | None = None
    notes: str | None = None
    slots: list[tuple[str, str, str]] = Field(default_factory=list)  # (요일, 시작, 끝)

    def conflicts(self, other: "Section") -> bool:
        return any(
            d1 == d2 and s1 < e2 and s2 < e1
            for d1, s1, e1 in self.slots
            for d2, s2, e2 in other.slots
        )


class Candidate(BaseModel):
    course_code: str
    name: str
    credits: Decimal
    completion_type: CompletionType
    bucket_label: str
    bucket_remaining: Decimal = Decimal(0)  # 이 구분에서 남은 학점
    mandatory: bool = False  # 반드시 이수해야 하는 지정 과목
    overview: str = ""  # 교과목 개요 앞부분 (추천 이유 설명용)
    area: str | None = None
    grade_year: int | None = None
    sections: list[Section]
    reasons: list[str] = Field(default_factory=list)
    cautions: list[str] = Field(default_factory=list)
    base_score: float = 0
    similarity: float | None = None
    score: float = 0
    section: Section | None = None  # 시간이 겹치지 않게 고른 분반


def _sections(rows: list[Mapping[str, Any]]) -> list[Section]:
    out = []
    for r in sorted(rows, key=lambda r: str(r["section"])):
        slots = [(s["day"], s["start"], s["end"]) for s in (r.get("schedule") or [])]
        out.append(
            Section(
                section=str(r["section"]),
                schedule_text=r.get("schedule_raw") or "시간 미정",
                professor=r.get("professor"),
                language=r.get("language"),
                cyber=r.get("cyber_type"),
                notes=r.get("notes"),
                slots=slots,
            )
        )
    return out


def _listed_bucket(rule: GraduationRule, code: str, name: str) -> Bucket | None:
    for b in rule.buckets:
        if any(matches_course(c, code, name) for c in b.required_courses):
            return b
    return None


def build_candidates(
    rule: GraduationRule,
    profile: StudentProfile,
    transcript: ParseResult,
    progress: Progress,
    offerings: Iterable[Mapping[str, Any]],
    course_names: Mapping[str, str],
    prerequisites: Mapping[str, list[str]],
    overviews: Mapping[str, str] | None = None,
) -> list[Candidate]:
    """점수 높은 순 후보. `prerequisites`는 학수번호 → 선수과목 학수번호."""
    earned = [r for r in transcript.rows if r.earned]
    earned_codes = {
        r.course_code for r in earned
    }  # F 등 미인정 과목은 다시 들어야 하므로 후보에 남는다
    earned_names = {name_key(r.course_name) for r in earned}

    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in offerings:
        groups[row["course_code"]].append(row)

    out: list[Candidate] = []
    for code, rows in groups.items():
        name = course_names.get(code)
        if not name or code in earned_codes or name_key(name) in earned_names:
            continue
        own = [r for r in rows if r["dept_code"] in rule.major_dept_codes]
        rows = own or rows
        first = rows[0]
        ctype = normalize_completion_type(first["completion_type"])
        listed = _listed_bucket(rule, code, name)
        if ctype in MAJOR_TYPES and not own:
            continue  # 다른 학과 전공
        # 성적표에 적힐 이수구분으로 학점이 쌓이는 버킷
        bucket = next((b for b in rule.buckets if ctype in b.completion_types), None) or listed
        if bucket is None:
            continue
        state = progress.bucket(bucket.key)
        missing = next(
            (
                (b, c)
                for b in progress.buckets
                for c in b.missing_courses
                if listed and b.key == listed.key and _same(listed, c.name, code, name)
            ),
            None,
        )
        # 필수 목록의 동일과목을 이미 이수했으면 다시 추천하지 않는다
        if listed and missing is None:
            continue
        grade = first.get("grade_year")
        area = first.get("liberal_domain")

        score, reasons, cautions = 0.0, [], []
        mandatory = bool(missing and missing[1].mandatory)
        if mandatory:
            score += P_MANDATORY
            reasons.append(f"아직 이수하지 않은 {missing[0].label} 지정 과목")
        elif ctype is CompletionType.MAJOR_REQUIRED and state.remaining > 0:
            score += P_LISTED
            reasons.append(f"전공필수 과목 (전공필수 {num(state.remaining)}학점 남음)")
        elif ctype in MAJOR_TYPES:
            if state.remaining > 0:
                reasons.append(f"{state.label} {num(state.remaining)}학점 남음")
        elif bucket.area_choice and area in state.areas_open and state.areas_remaining:
            reasons.append(f"{state.label} '{area}' 영역 미이수")
        else:
            continue  # 필요하지 않은 교양
        if not mandatory and grade and grade > profile.next_term_grade:
            continue
        if mandatory and grade and grade > profile.next_term_grade:
            score -= P_MANDATORY / 2
            cautions.append(f"{grade}학년 과목이라 지금 듣기에는 이를 수 있음")
        if state.remaining > 0:
            score += P_BUCKET
        if grade == profile.next_term_grade:
            score += P_GRADE
            reasons.append(f"{grade}학년 개설 과목")
        unmet = [p for p in prerequisites.get(code, []) if p not in earned_codes]
        if unmet:
            score += P_PREREQ
            names = ", ".join(course_names.get(p, p) for p in unmet)
            cautions.append(f"선수과목 확인 필요: {names}")
        out.append(
            Candidate(
                course_code=code,
                name=name,
                credits=Decimal(str(first["credits"])),
                completion_type=ctype,
                bucket_label=state.label,
                bucket_remaining=state.remaining,
                mandatory=mandatory,
                overview=" ".join((overviews or {}).get(code, "").split())[:OVERVIEW_CHARS],
                area=area,
                grade_year=grade,
                sections=_sections(rows),
                reasons=reasons,
                cautions=cautions,
                base_score=score,
                score=score,
            )
        )
    return _sorted(out)


def _same(bucket: Bucket, ref_name: str, code: str, name: str) -> bool:
    return any(
        c.name == ref_name and matches_course(c, code, name) for c in bucket.required_courses
    )


def _sorted(cands: Iterable[Candidate]) -> list[Candidate]:
    return sorted(cands, key=lambda c: (-c.score, c.grade_year or 9, c.course_code))


def rank_by_interest(
    candidates: Iterable[Candidate], matches: Iterable[CourseMatch]
) -> list[Candidate]:
    """관심 분야 유사도를 후보 안에서 0~1로 환산해 더한다. 유사도가 없으면 원래 순서."""
    sims = {m.course_code: m.similarity for m in matches}
    cands = [c.model_copy(update={"similarity": sims.get(c.course_code)}) for c in candidates]
    known = [c.similarity for c in cands if c.similarity is not None]
    if not known:
        return _sorted(cands)
    low, span = min(known), max(known) - min(known)
    for c in cands:
        if c.similarity is not None and span > 0:
            c.score = c.base_score + P_INTEREST * (c.similarity - low) / span
    return _sorted(cands)


def make_plan(
    ranked: Iterable[Candidate],
    *,
    max_credits: Decimal = MAX_CREDITS,
    max_picks: int = MAX_PICKS,
) -> list[Candidate]:
    """순서대로 담되 학점 상한을 넘거나 시간이 겹치면 건너뛴다. 겹치지 않는 분반을 함께 정한다."""
    plan: list[Candidate] = []
    total = Decimal(0)
    for c in ranked:
        if len(plan) >= max_picks:
            break
        if total + c.credits > max_credits:
            continue
        if c.area and c.area in {p.area for p in plan}:
            continue  # 균형교양은 영역마다 한 과목
        filled = sum((p.credits for p in plan if p.bucket_label == c.bucket_label), Decimal(0))
        if not c.mandatory and filled >= c.bucket_remaining:
            continue  # 앞에서 담은 과목으로 이 구분의 남은 학점이 이미 찬다
        section = next(
            (s for s in c.sections if not any(s.conflicts(p.section) for p in plan)), None
        )
        if section is None:
            continue
        plan.append(c.model_copy(update={"section": section}))
        total += c.credits
    return plan
