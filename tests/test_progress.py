"""학업현황 계산 (가짜 규칙·성적)."""

from decimal import Decimal

from core.models import (
    AdmissionType,
    ParseResult,
    SecondMajor,
    SecondMajorType,
    StudentProfile,
    StudentType,
)
from core.progress import analyze, summary_lines
from core.rules import GraduationRule
from core.transcript import parse
from tests.rule_factory import make_rule
from tests.xlsx_factory import make_row, make_xlsx


def profile(**over) -> StudentProfile:
    base = {
        "student_type": StudentType.DOMESTIC_REGULAR,
        "dept_code": "9999",
        "admission_year": 2026,
        "next_term_grade": 2,
    }
    return StudentProfile(**{**base, **over})


def rule(**over) -> GraduationRule:
    return GraduationRule.model_validate(make_rule(**over))


def transcript(*rows) -> ParseResult:
    return parse(make_xlsx(list(rows)))


def test_구분별_학점과_남은_학점을_합산한다():
    t = transcript(
        make_row(1, code="000001", name="가짜필수"),
        make_row(2, code="000002", name="다른전필", grade="F", point="0"),
        make_row(3, code="000003", name="교선", ctype="교선", credits="2"),
    )
    p = analyze(rule(), profile(), t)
    assert (p.total_earned, p.total_remaining) == (Decimal(5), Decimal(125))
    major = p.bucket("MAJOR_REQUIRED")
    assert (major.earned, major.remaining) == (Decimal(3), Decimal(21))
    assert major.missing_courses == []
    assert p.other_earned == Decimal(2)
    assert [r.course_name for r in p.retakes] == ["다른전필"]


def test_미이수_필수과목은_학점이_차도_완료가_아니다():
    t = transcript(*[make_row(i, code=f"00010{i}", name=f"과목{i}") for i in range(1, 9)])
    major = analyze(rule(), profile(), t).bucket("MAJOR_REQUIRED")
    assert major.remaining == 0
    assert [c.name for c in major.missing_courses] == ["가짜필수"]
    assert not major.done


def test_제외_영역_균형교양은_세지_않는다():
    t = transcript(
        make_row(1, code="000011", name="a", ctype="균필", area="가"),
        make_row(2, code="000012", name="b", ctype="균필", area="나"),
    )
    b = analyze(rule(), profile(), t).bucket("BALANCED")
    assert b.earned == Decimal(3)
    assert b.areas_done == ["나"]
    assert b.areas_remaining == 2


def test_편입생_인증_면제와_다전공_안내():
    r = rule(certifications_exempt_admission=["편입학"])
    p = analyze(
        r,
        profile(
            admission_type=AdmissionType.TRANSFER,
            transfer_grade=3,
            second_majors=[SecondMajor(kind=SecondMajorType.DOUBLE, name="가짜과")],
        ),
        transcript(make_row(1)),
    )
    assert p.certifications_required == 0
    assert "계산하지 않았습니다" in p.notices[0]


def test_요약에는_과목별_등급이_없다():
    p = analyze(rule(), profile(), transcript(make_row(1, name="비밀과목", grade="C0")))
    text = "\n".join(summary_lines(p))
    assert "비밀과목" not in text and "C0" not in text
