import pytest

from core.completion import is_ambiguous, normalize_completion_type
from core.models import CompletionType as CT


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("전필", CT.MAJOR_REQUIRED),
        ("전공필수", CT.MAJOR_REQUIRED),
        ("전선", CT.MAJOR_ELECTIVE),
        ("전공선택", CT.MAJOR_ELECTIVE),
        ("전공기초", CT.MAJOR_BASIC),
        ("공필", CT.COMMON_LIBERAL_REQUIRED),
        ("공통교양필수", CT.COMMON_LIBERAL_REQUIRED),
        ("중핵필수", CT.COMMON_LIBERAL_REQUIRED),
        ("교양필수", CT.COMMON_LIBERAL_REQUIRED),
        ("균필", CT.BALANCED_LIBERAL_REQUIRED),
        ("기필", CT.BASIC_LIBERAL_REQUIRED),
        ("학문기초교양", CT.BASIC_LIBERAL_REQUIRED),
        ("전공기초교양", CT.BASIC_LIBERAL_REQUIRED),
        ("교선", CT.LIBERAL_ELECTIVE),
        ("교양선택(1영역)", CT.LIBERAL_ELECTIVE),
        ("교양선택 (2영역)", CT.LIBERAL_ELECTIVE),
        ("중핵필수선택", CT.LIBERAL_ELECTIVE),
        ("자유선택교양", CT.LIBERAL_ELECTIVE),
        ("교직", CT.TEACHING),
        ("ROTC", CT.ROTC),
        ("교양", CT.LIBERAL_ELECTIVE),
        ("모르는구분", CT.UNKNOWN),
        ("", CT.UNKNOWN),
        (None, CT.UNKNOWN),
    ],
)
def test_이수구분_정규화(raw, expected):
    assert normalize_completion_type(raw) is expected


def test_교양만_적힌_경우는_모호함으로_표시():
    assert is_ambiguous("교양")
    assert not is_ambiguous("교선")
