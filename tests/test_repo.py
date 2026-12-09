from unittest.mock import MagicMock

import pytest

from core import repo as repo_mod
from core.repo import ForbiddenTableError, Repo, check_read, check_write


@pytest.fixture
def client() -> MagicMock:
    return MagicMock()


# --- 허용 목록 ---
def test_읽기_허용_테이블은_계약과_일치한다():
    assert {
        "departments",
        "courses",
        "course_offerings",
        "course_prerequisites",
        "course_syllabi",
    } == repo_mod.SHARED_READ_TABLES
    assert repo_mod.SHARED_READ_TABLES <= repo_mod.READ_TABLES
    assert all(t.startswith("fp_") for t in repo_mod.READ_TABLES - repo_mod.SHARED_READ_TABLES)


def test_쓰기_허용_테이블은_모두_fp_접두사():
    assert repo_mod.WRITE_TABLES
    assert all(t.startswith("fp_") for t in repo_mod.WRITE_TABLES)


@pytest.mark.parametrize(
    "table",
    [
        "users",
        "user_courses",
        "user_profiles",
        "auth_sessions",
        "course_import_previews",
        "auth.users",
    ],
)
def test_개인정보_테이블은_읽지_않는다(table):
    with pytest.raises(ForbiddenTableError):
        check_read(table)


@pytest.mark.parametrize("table", ["curricula", "careers", "fp_unknown"])
def test_허용_목록_밖_테이블_읽기는_예외(table):
    with pytest.raises(ForbiddenTableError):
        check_read(table)


@pytest.mark.parametrize("table", [*sorted(repo_mod.SHARED_READ_TABLES), "users"])
def test_기존_테이블_쓰기는_예외(table):
    with pytest.raises(ForbiddenTableError):
        check_write(table)


def test_허용_안_된_fp_테이블_쓰기도_예외():
    with pytest.raises(ForbiddenTableError):
        check_write("fp_not_created_yet")


def test_fp_테이블_쓰기는_허용():
    check_write("fp_schema_migrations")


def test_허용_안_된_테이블은_클라이언트를_호출하기_전에_막는다(client):
    r = Repo(client)
    with pytest.raises(ForbiddenTableError):
        r._select("users", ("id",))
    with pytest.raises(ForbiddenTableError):
        r._writer("courses")
    client.table.assert_not_called()


# --- 컬럼 명시 ---
def test_select_별표는_금지(client):
    with pytest.raises(ValueError):
        Repo(client)._select("courses", ("*",))


def test_계약에_없는_컬럼은_금지(client):
    with pytest.raises(ValueError):
        Repo(client)._select("courses", ("course_code", "secret_column"))


# --- 조회 함수 ---
def test_count_offerings는_term_필터를_건다(client):
    builder = client.table.return_value.select.return_value
    builder.eq.return_value.execute.return_value = MagicMock(count=1234, data=[])

    assert Repo(client).count_offerings("2026-1") == 1234

    client.table.assert_called_once_with("course_offerings")
    client.table.return_value.select.assert_called_once_with("id", count="exact", head=True)
    builder.eq.assert_called_once_with("term", "2026-1")


def test_count_offerings_건수가_없으면_0(client):
    builder = client.table.return_value.select.return_value
    builder.eq.return_value.execute.return_value = MagicMock(count=None, data=[])
    assert Repo(client).count_offerings("2026-1") == 0


def test_list_departments는_계약_컬럼만_조회한다(client):
    builder = client.table.return_value.select.return_value
    builder.order.return_value.execute.return_value = MagicMock(
        data=[{"code": "3270", "name": "데이터사이언스학과", "college": "소프트웨어융합대학"}]
    )

    depts = Repo(client).list_departments()

    client.table.assert_called_once_with("departments")
    client.table.return_value.select.assert_called_once_with("code,name,college")
    assert depts[0].name == "데이터사이언스학과"


def test_list_offerings는_빈_페이지까지_나눠_받는다(client):
    q = client.table.return_value.select.return_value.eq.return_value.order.return_value
    pages = [[{"id": 1}, {"id": 2}], [{"id": 3}], []]
    q.range.return_value.execute.side_effect = [MagicMock(data=p) for p in pages]

    rows = Repo(client).list_offerings("2026-1", ("id", "dept_code"), page_size=2)

    assert [r["id"] for r in rows] == [1, 2, 3]
    client.table.return_value.select.assert_called_with("id,dept_code")
    client.table.return_value.select.return_value.eq.assert_called_with("term", "2026-1")
    # 서버가 page_size보다 적게 줘도 받은 행 수만큼 이어서 요청
    assert [c.args for c in q.range.call_args_list] == [(0, 1), (2, 3), (3, 4)]


def test_existing_course_codes는_나눠서_in_조회(client):
    q = client.table.return_value.select.return_value.in_.return_value
    q.execute.side_effect = [
        MagicMock(data=[{"course_code": "000001"}]),
        MagicMock(data=[{"course_code": "000003"}]),
    ]
    found = Repo(client).existing_course_codes(["000003", "000001", "000002", "000001"], chunk=2)
    assert found == {"000001", "000003"}
    calls = client.table.return_value.select.return_value.in_.call_args_list
    assert [c.args for c in calls] == [
        ("course_code", ["000001", "000002"]),
        ("course_code", ["000003"]),
    ]


def test_fp_graduation_rules는_읽기_쓰기_허용():
    check_read("fp_graduation_rules")
    check_write("fp_graduation_rules")


def test_upsert_rules(client):
    rows = [{"id": "X-2026", "dept_code": "1", "rule": {}}]
    assert Repo(client).upsert_rules(rows) == 1
    client.table.assert_called_once_with("fp_graduation_rules")
    client.table.return_value.upsert.assert_called_once_with(rows, on_conflict="id")


def test_upsert_rules_모르는_컬럼은_거부(client):
    with pytest.raises(ValueError, match="secret"):
        Repo(client).upsert_rules([{"id": "X", "secret": 1}])
    client.table.assert_not_called()


def test_get_rule은_입학년도_범위로_찾는다(client):
    q = client.table.return_value.select.return_value
    q.eq.return_value.lte.return_value.gte.return_value.execute.return_value = MagicMock(
        data=[{"id": "X-2024", "rule": {"id": "X-2024"}}]
    )
    assert Repo(client).get_rule("3516", 2025) == {"id": "X-2024"}
    q.eq.assert_called_once_with("dept_code", "3516")
    q.eq.return_value.lte.assert_called_once_with("admission_from", 2025)
    q.eq.return_value.lte.return_value.gte.assert_called_once_with("admission_to", 2025)
