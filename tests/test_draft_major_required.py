from unittest.mock import MagicMock

from scripts.draft_major_required import aggregate, render_markdown, run, select_rows


def off(code, term="2026-1", dept="3516", owner=None, ct="전공필수", gy=2, cr=3):
    return {"term": term, "course_code": code, "dept_code": dept, "owner_dept_name": owner,
            "completion_type": ct, "grade_year": gy, "credits": cr}  # fmt: skip


def test_대상_학과와_이수구분만_고른다():
    rows = [
        off("000001"),
        off("000002", ct="전공선택"),
        off("000003", dept="1000"),
        off("000004", dept="9005", owner="인공지능데이터사이언스학과", ct="전공기초"),
        off("000005", dept="3225", ct="전필"),
    ]
    assert [r["course_code"] for r in select_rows(rows, ["3225", "3516"])] == [
        "000001",
        "000004",
        "000005",
    ]


def test_학수번호별로_묶는다():
    rows = [off("000001", term="2026-1"), off("000001", term="2026-2"), off("000001", dept="3225")]
    [it] = aggregate(rows, {"000001": "가짜과목"})
    assert it["name"] == "가짜과목" and it["sections"] == 3
    assert it["terms"] == {"2026-1", "2026-2"} and it["dept_codes"] == {"3225", "3516"}


def test_run과_보고서():
    repo = MagicMock()
    repo.list_offerings.side_effect = lambda term, cols: [off("000001", term=term)]
    repo.list_courses.return_value = [{"course_code": "000001", "name": "가짜과목", "credits": 3}]
    items = run(repo, ["2026-1", "2026-2"], ["3516"])
    md = render_markdown(items, ["2026-1", "2026-2"], ["3516"])
    assert (
        "## 전공필수 (1과목)" in md
        and "| 000001 | 가짜과목 | 3 | 2 | 2026-1, 2026-2 | 3516 | 2 |" in md
    )
