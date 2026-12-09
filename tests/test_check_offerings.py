from unittest.mock import MagicMock

from core.repo import Department
from scripts.check_offerings import COLUMNS, render_markdown, run, summarize

DEPTS = {"3210": "데이터사이언스학과", "1000": "국어국문학과"}


def row(i, code="000001", dept_code="3210", dept_name="데이터사이언스학과", owner=None, ct="전필"):
    return {
        "id": i,
        "course_code": code,
        "dept_code": dept_code,
        "dept_name": dept_name,
        "owner_dept_name": owner,
        "completion_type": ct,
    }


def test_summarize_항목별_집계():
    rows = [
        row(1),
        row(2, code="000002", ct="전선"),
        row(3, dept_code=None, dept_name="신설학과"),
        row(4, dept_code="", dept_name="신설학과"),
        row(5, dept_code="9999", dept_name="모르는학과"),
        row(6, dept_name="인공지능데이터사이언스학과"),  # 같은 코드, 다른 이름
        row(7, dept_code="1000", dept_name="국어국문학과", owner="교양학부"),
    ]
    rep = summarize("2026-1", rows, DEPTS)

    assert rep.total == 7
    assert rep.distinct_courses == 2
    assert rep.missing_dept_code == 2
    assert rep.missing_dept_code_names == [("신설학과", 2)]
    assert rep.unknown_dept_codes == [("9999", "모르는학과", 1)]
    assert rep.multi_name_codes == [("3210", ["데이터사이언스학과", "인공지능데이터사이언스학과"])]
    assert rep.name_mismatch == [("3210", "인공지능데이터사이언스학과", "데이터사이언스학과")]
    assert rep.owner_differs == 1
    assert sum(n for *_, n in rep.focus_rows) == 3  # 행 1·2·6
    assert dict(rep.completion_types) == {"전필": 6, "전선": 1}


def test_render_markdown_요약_포함():
    md = render_markdown(summarize("2026-1", [row(1), row(2, dept_code=None)], DEPTS))
    assert "# 개설강좌 학과 코드 점검 — 2026-1" in md
    assert "`dept_code` 비어 있음: 1" in md


def test_run은_repo로_학과와_개설강좌를_읽는다():
    repo = MagicMock()
    repo.list_departments.return_value = [Department(code="3210", name="데이터사이언스학과")]
    repo.list_offerings.return_value = [row(1)]
    rep = run(repo, "2026-1")
    repo.list_offerings.assert_called_once_with("2026-1", COLUMNS)
    assert rep.total == 1
