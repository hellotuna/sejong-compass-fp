import pytest
from pydantic import ValidationError

from core.models import (
    AdmissionType,
    Certification,
    SecondMajor,
    SecondMajorType,
    StudentProfile,
    StudentType,
    SupportScope,
)
from core.profile import TRANSFER_NOTICE, eligibility_errors, profile_notices

SCOPE = SupportScope(years_by_dept={"3516": [2024, 2025, 2026]})


def profile(**kw) -> StudentProfile:
    base = {
        "student_type": StudentType.DOMESTIC_REGULAR,
        "dept_code": "3516",
        "admission_year": 2025,
        "next_term_grade": 2,
    }
    return StudentProfile(**{**base, **kw})


def test_지원_범위_안이면_오류_없음():
    assert eligibility_errors(profile(), SCOPE) == []


@pytest.mark.parametrize("st", [StudentType.INTERNATIONAL, StudentType.EXCHANGE])
def test_국내_정규_학생이_아니면_불가(st):
    errs = eligibility_errors(profile(student_type=st), SCOPE)
    assert any("국내 정규 학생만" in e for e in errs)


def test_지원_입학년도_밖이면_범위와_함께_안내():
    errs = eligibility_errors(profile(admission_year=2018), SCOPE)
    assert errs == ["2018학년도 입학자는 지원하지 않습니다 (지원 입학년도: 2024~2026)."]


def test_규칙이_없는_학과는_준비_중():
    assert eligibility_errors(profile(dept_code="1000"), SCOPE) == [
        "선택한 학과는 아직 지원하지 않습니다(준비 중)."
    ]


def test_빈_범위면_모두_준비_중():
    assert eligibility_errors(profile(), SupportScope()) != []


def test_편입학은_편입_학년_필수():
    with pytest.raises(ValidationError):
        profile(admission_type=AdmissionType.TRANSFER)
    with pytest.raises(ValidationError):
        profile(transfer_grade=3)


def test_편입생_안내():
    p = profile(admission_type=AdmissionType.TRANSFER, transfer_grade=3)
    assert TRANSFER_NOTICE in profile_notices(p)


def test_다전공_입력():
    p = profile(
        second_majors=[SecondMajor(kind=SecondMajorType.MINOR, name="경영학과", dept_code="2110")]
    )
    assert p.second_majors[0].kind is SecondMajorType.MINOR


def test_학년은_수업연한을_넘을_수_없다():
    assert any("수업연한(4년)" in e for e in eligibility_errors(profile(next_term_grade=5), SCOPE))
    five = SupportScope(years_by_dept={"3516": [2025]}, program_years_by_dept={"3516": 5})
    assert eligibility_errors(profile(next_term_grade=5), five) == []


def test_초과학기생_안내():
    assert any("수업연한 초과자" in n for n in profile_notices(profile(extra_semester=True)))


def test_졸업인증_입력():
    p = profile(certifications=[Certification.ENGLISH, Certification.SW_CODING])
    assert len(p.certifications) == 2
