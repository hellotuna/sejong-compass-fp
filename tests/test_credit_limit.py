"""다음 학기 최대 신청 학점 (수강편람 p6)."""

import pytest

from core.credit_limit import QUOTE_BASE, QUOTE_HIGH, credit_limit
from tests.test_progress import profile, transcript
from tests.xlsx_factory import make_row


def term(points, year="2026", season="2학기", credits="3", grade="A0"):
    return [
        make_row(i, year, season, f"{year}{season[0]}{i:02}", f"{year}{season}{i}",
                 credits=credits, point=p, grade=grade)
        for i, p in enumerate(points)
    ]  # fmt: skip


P1 = make_row(90, "2026", "2학기", "000901", "패스", credits="1", grading="P/NP", grade="P", point=None)  # fmt: skip


def limit(*rows, dept="인공지능데이터사이언스학과", **over):
    return credit_limit(profile(**over), transcript(*rows), dept)


def test_직전학기_16학점과_평점_3점5면_21학점():
    # 15학점 + P 1학점 = 16학점, P는 평점에서 뺀다
    r = limit(*term(["3.5"] * 5), P1)
    assert r.max_credits == 21
    assert r.quotes == [QUOTE_BASE, QUOTE_HIGH]


def test_학점이_모자라면_18학점():
    r = limit(*term(["4.5"] * 5))
    assert r.max_credits == 18
    assert "16학점 미만" in r.reason and "평점이" not in r.reason


def test_평점이_모자라면_18학점():
    r = limit(*term(["3.5"] * 5 + ["3.0"]))
    assert r.max_credits == 18 and "3.5 미만" in r.reason


def test_F는_취득학점에서_빼고_평점에는_0점으로_넣는다():
    f = make_row(50, "2026", "2학기", "000950", "낙제", grade="F", point="0.0")
    assert limit(*term(["4.0"] * 6), f).max_credits == 18


def test_직전학기만_보고_계절학기는_건너뛴다():
    old, last = term(["2.0"] * 6, year="2025", grade="C0"), term(["4.0"] * 6)
    winter = make_row(60, "2026", "겨울학기", "000960", "계절", grade="C0", point="2.0")
    r = limit(*old, *last, winter)
    assert r.max_credits == 21 and "2026-2" in r.reason


@pytest.mark.parametrize(("year", "expected"), [(2020, 20), (2021, 18)])
def test_데이터사이언스학과는_2020학년도_입학자까지_기본_20학점(year, expected):
    r = limit(*term(["3.0"] * 6), dept="데이터사이언스학과", admission_year=year)
    assert r.max_credits == expected


def test_초과학기생은_18학점():
    assert limit(*term(["4.5"] * 6), extra_semester=True).max_credits == 18


def test_성적이_없으면_기본_한도와_조건을_안내한다():
    r = limit(make_row(1, "2026", "2학기", grading="P/NP", grade="P", point=None))
    assert r.max_credits == 18 and "확인할 수 없음" in r.reason


def test_요약에_평점_값을_넣지_않는다():
    text = "\n".join(limit(*term(["4.0"] * 6)).lines())
    assert "4.0" not in text and "A0" not in text
