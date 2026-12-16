"""추천 후보·우선순위·시간표 (가짜 규칙·개설강좌)."""

from decimal import Decimal

from core.models import CourseMatch
from core.progress import analyze
from core.recommend import build_candidates, make_plan, rank_by_interest
from tests.rule_factory import make_rule
from tests.test_progress import profile, rule, transcript
from tests.xlsx_factory import make_row

NAMES = {
    "000001": "가짜필수", "000020": "전선A", "000021": "전선B", "000022": "타과전선",
    "000023": "4학년전선", "000030": "균형나", "000031": "균형가", "000040": "교양선택",
}  # fmt: skip


def offer(
    code, ctype="전공선택", grade=2, dept="9999", day="MON", start="09:00", end="10:30", **kw
):
    return {
        "course_code": code, "dept_code": dept, "section": "001", "completion_type": ctype,
        "grade_year": grade, "credits": 3, "schedule_raw": f"{day}{start}",
        "schedule": [{"day": day, "start": start, "end": end}], **kw,
    }  # fmt: skip


OFFERINGS = [
    offer("000001", "전공필수", day="TUE"),
    offer("000020", day="MON"),
    offer("000021", day="MON", start="10:00", end="11:30"),
    offer("000022", dept="1111"),
    offer("000023", grade=4),
    offer("000030", "균필", dept="9005", day="WED", liberal_domain="나"),
    offer("000031", "균필", dept="9005", day="THU", liberal_domain="가"),
    offer("000040", "교양선택", dept="9005"),
]


def elective_rule():
    data = make_rule()
    data["buckets"].append(
        {
            "key": "MAJOR_ELECTIVE",
            "label": "전공선택",
            "min_credits": "36",
            "completion_types": ["전공선택"],
            "sources": [{"page": 3}],
        }
    )
    return rule(buckets=data["buckets"])


def candidates(*rows, prereqs=None):
    r, p = elective_rule(), profile()
    t = transcript(*(rows or [make_row(1, code="000099", name="이수함")]))
    return build_candidates(r, p, t, analyze(r, p, t), OFFERINGS, NAMES, prereqs or {})


def codes(cands):
    return [c.course_code for c in cands]


def test_미이수_필수가_먼저이고_필요_없는_과목은_뺀다():
    got = codes(candidates())
    assert got[0] == "000001"
    # 타 학과 전공, 4학년 과목, 제외 영역 균형교양, 교양선택은 후보가 아니다
    assert set(got) == {"000001", "000020", "000021", "000030"}


def test_이수한_과목은_빼고_F는_다시_후보가_된다():
    assert "000001" not in codes(candidates(make_row(1, code="000001", name="가짜필수")))
    failed = make_row(1, code="000001", name="가짜필수", grade="F", point="0")
    assert "000001" in codes(candidates(failed))


def test_선수과목을_듣지_않았으면_뒤로_밀고_주의를_단다():
    got = candidates(prereqs={"000020": ["000001"]})
    c = next(c for c in got if c.course_code == "000020")
    assert got[-1] is c
    assert "가짜필수" in c.cautions[0]


def test_관심_분야가_순서를_바꾼다():
    ranked = rank_by_interest(
        candidates(),
        [
            CourseMatch(course_code="000021", similarity=0.8),
            CourseMatch(course_code="000020", similarity=0.5),
        ],
    )
    order = codes(ranked)
    assert order.index("000021") < order.index("000020")


def test_시간이_겹치거나_학점_상한을_넘으면_담지_않는다():
    plan = make_plan(candidates())
    assert codes(plan) == ["000001", "000020", "000030"]
    assert all(c.section for c in plan)
    assert codes(make_plan(candidates(), max_credits=Decimal(3))) == ["000001"]


def test_담은_과목으로_남은_학점이_차면_같은_구분을_더_담지_않는다():
    cands = [
        c.model_copy(update={"bucket_remaining": Decimal(3)})
        for c in candidates()
        if c.course_code in {"000020", "000021"}
    ]
    other_day = cands[1].sections[0].model_copy(update={"slots": []})
    cands[1] = cands[1].model_copy(update={"sections": [other_day]})
    assert codes(make_plan(cands)) == [cands[0].course_code]
    cands[1].mandatory = True
    assert len(make_plan(cands)) == 2
