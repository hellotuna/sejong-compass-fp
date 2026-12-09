from decimal import Decimal

import pytest

from core.models import CompletionType as CT
from core.models import Grading, TermSeason
from core.transcript import (
    MAX_ROWS,
    TranscriptError,
    apply_course_matches,
    completed_regular_terms,
    parse,
    suggest_standing,
)
from tests.xlsx_factory import HEADER, make_row, make_xlsx


def test_기본_파싱():
    res = parse(
        make_xlsx(
            [
                make_row(1),
                make_row(2, code="000002", season="겨울학기", ctype="교선", area="사상과역사"),
            ]
        )
    )
    assert len(res.rows) == 2
    r = res.rows[0]
    assert (r.year, r.season, r.course_code, r.term) == (2024, TermSeason.FIRST, "000001", "2024-1")
    assert r.completion_type is CT.MAJOR_REQUIRED and r.completion_type_raw == "전필"
    assert r.credits == Decimal("3") and r.grade_point == Decimal("4.0")
    assert r.grading is Grading.GRADE and r.earned
    assert res.rows[1].season is TermSeason.WINTER and res.rows[1].area == "사상과역사"
    assert res.warnings == []


def test_학수번호는_문자열로_앞자리_0_유지():
    res = parse(make_xlsx([make_row(1, code="000123")]))
    assert res.rows[0].course_code == "000123"


def test_숫자로_저장된_연도와_학점도_읽는다():
    res = parse(make_xlsx([make_row(1, year=2025, credits=0.5)]))
    assert res.rows[0].year == 2025 and res.rows[0].credits == Decimal("0.5")


@pytest.mark.parametrize("grade", ["F", "FA", "NP", "I"])
def test_미인정_등급은_학점_인정_안함(grade):
    res = parse(make_xlsx([make_row(1, grade=grade)]))
    assert not res.rows[0].earned
    assert res.earned_credits == 0


def test_PNP_과목():
    res = parse(make_xlsx([make_row(1, grading="P/NP", grade="P", point=None)]))
    assert res.rows[0].grading is Grading.PASS_FAIL and res.rows[0].earned


def test_알_수_없는_등급은_미인정과_경고():
    res = parse(make_xlsx([make_row(1, grade="W")]))
    assert not res.rows[0].earned
    assert any("알 수 없는 등급" in w for w in res.warnings)


def test_알_수_없는_이수구분은_미상과_경고():
    res = parse(make_xlsx([make_row(1, ctype="이상한구분")]))
    assert res.rows[0].completion_type is CT.UNKNOWN
    assert any("이상한구분" in w for w in res.warnings)


def test_교양만_적힌_과목은_교양선택과_경고():
    res = parse(make_xlsx([make_row(1, ctype="교양")]))
    assert res.rows[0].completion_type is CT.LIBERAL_ELECTIVE
    assert any("'교양'으로만" in w for w in res.warnings)


def test_개인정보_열은_값을_읽지_않고_버린다():
    header = [*HEADER, "성명", "학번"]
    row = [*make_row(1), "홍길동", "18011739"]
    res = parse(make_xlsx([row], header=header))
    assert res.dropped_columns == ["성명", "학번"]
    dumped = res.model_dump_json()
    assert "홍길동" not in dumped and "18011739" not in dumped


def test_머리글_위치가_달라도_찾는다():
    data = make_xlsx([make_row(1)], title_rows=(), extra_before_header=(("안내",), ("",), ("",)))
    assert len(parse(data).rows) == 1


def test_빈_행과_학수번호_없는_합계_행은_건너뛴다():
    rows = [make_row(1), [None] * 13, [None, None, None, None, "합계", None, None, None, "3"]]
    assert len(parse(make_xlsx(rows)).rows) == 1


def test_연도나_학기를_못_읽으면_건너뛰고_행번호로_경고():
    res = parse(make_xlsx([make_row(1), make_row(2, code="000002", season="?학기")]))
    assert len(res.rows) == 1
    assert any("건너뛴 행" in w for w in res.warnings)


def test_재수강_중복은_최신_성적만_인정():
    rows = [
        make_row(1, year="2018", season="1학기", grade="C+"),
        make_row(2, year="2019", season="2학기", grade="A0"),
    ]
    res = parse(make_xlsx(rows))
    old, new = res.rows
    assert old.superseded and not old.earned
    assert not new.superseded and new.earned
    assert res.earned_credits == Decimal("3")
    assert any("가장 최근 성적" in w for w in res.warnings)


def test_필수_열이_없으면_실패():
    header = [h for h in HEADER if h != "등급"]
    with pytest.raises(TranscriptError, match="등급"):
        parse(make_xlsx([make_row(1)[:10] + make_row(1)[11:]], header=header))


def test_머리글이_없으면_실패():
    with pytest.raises(TranscriptError, match="머리글"):
        parse(make_xlsx([make_row(1)], header=["가", "나", "다"]))


def test_엑셀이_아니면_실패():
    with pytest.raises(TranscriptError, match="엑셀"):
        parse(b"not an excel file")


def test_성적_행이_없으면_실패():
    with pytest.raises(TranscriptError, match="성적 행"):
        parse(make_xlsx([]))


def test_행이_너무_많으면_실패():
    with pytest.raises(TranscriptError, match="행이 너무"):
        parse(make_xlsx([make_row(i, code=f"{i:06d}") for i in range(MAX_ROWS + 1)]))


# --- 교과목 DB 대조 ---
def test_외부_인정_학점과_매칭_안_된_학수번호():
    rows = [
        make_row(1, code="000001"),
        make_row(2, code="F00001", ctype="교양", grading="P/NP", grade="P", dept=None),
        make_row(3, code="999999", dept="3516"),
    ]
    res = apply_course_matches(parse(make_xlsx(rows)), known_codes={"000001"})
    assert res.unmatched_codes == ["999999", "F00001"]
    assert [r.external for r in res.rows] == [False, True, False]
    assert res.rows[1].earned  # 외부 인정 학점도 학점은 인정
    assert any("외부 인정 학점" in w for w in res.warnings)
    assert any("999999" in w for w in res.warnings)


# --- 학년 제안 ---
def _rows(terms):
    data = make_xlsx(
        [make_row(i, year=y, season=s, code=f"{i:06d}") for i, (y, s) in enumerate(terms)]
    )
    return parse(data).rows


def test_정규학기_수로_다음_학년_제안_계절학기_제외():
    rows = _rows([("2018", "1학기"), ("2018", "2학기"), ("2018", "겨울학기"), ("2019", "1학기")])
    assert completed_regular_terms(rows) == 3
    st = suggest_standing(rows)
    assert (st.grade, st.extra_semester, st.completed_regular_terms) == (2, False, 3)


def test_휴학으로_연도가_비어도_학기_수로_계산():
    rows = _rows([("2018", "1학기"), ("2018", "2학기"), ("2024", "1학기"), ("2025", "2학기")])
    assert suggest_standing(rows).grade == 3


def test_7학기_이수면_4학년_초과학기_아님():
    rows = _rows([(str(2018 + i // 2), "1학기" if i % 2 == 0 else "2학기") for i in range(7)])
    assert suggest_standing(rows).model_dump(include={"grade", "extra_semester"}) == {
        "grade": 4,
        "extra_semester": False,
    }


def test_8학기_이상이면_4학년_초과학기():
    rows = _rows([(str(2018 + i // 2), "1학기" if i % 2 == 0 else "2학기") for i in range(8)])
    st = suggest_standing(rows)
    assert (st.grade, st.extra_semester) == (4, True)


def test_5년제는_5학년까지_10학기부터_초과학기():
    rows = _rows([(str(2018 + i // 2), "1학기" if i % 2 == 0 else "2학기") for i in range(8)])
    st = suggest_standing(rows, program_years=5)
    assert (st.grade, st.extra_semester) == (5, False)
    rows10 = _rows([(str(2018 + i // 2), "1학기" if i % 2 == 0 else "2학기") for i in range(10)])
    assert suggest_standing(rows10, program_years=5).extra_semester


def test_편입생은_편입_학년부터():
    assert suggest_standing(_rows([("2024", "1학기")]), transfer_grade=3).grade == 3
    assert (
        suggest_standing(_rows([("2024", "1학기"), ("2024", "2학기")]), transfer_grade=3).grade == 4
    )


def test_성적이_없으면_1학년():
    assert suggest_standing([]).grade == 1
