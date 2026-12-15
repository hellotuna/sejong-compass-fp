from unittest.mock import MagicMock

import pytest

from core import repo as repo_mod
from core.repo import ForbiddenTableError, Repo, check_read, check_rpc, check_write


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


# --- fp_handbook_* ---
def test_수강편람_테이블은_읽기_쓰기_허용():
    for table in ("fp_handbook_documents", "fp_handbook_chunks"):
        check_read(table)
        check_write(table)


def test_rpc는_허용한_fp_함수만():
    check_rpc("fp_match_handbook_chunks")
    for fn in ("match_documents", "fp_unknown", "exec_sql"):
        with pytest.raises(ForbiddenTableError):
            check_rpc(fn)


def test_허용_안_된_함수는_클라이언트를_호출하기_전에_막는다(client):
    with pytest.raises(ForbiddenTableError):
        Repo(client)._rpc("match_documents", {})
    client.rpc.assert_not_called()


def _chunk(cid: str, hid: str = "H-1") -> dict:
    return {"id": cid, "handbook_id": hid, "content": "x", "embedding": [0.1], "embed_model": "m"}


def test_replace_handbook_chunks는_upsert_후_옛_청크만_지운다(client):
    q = client.table.return_value.select.return_value.eq.return_value.order.return_value
    q.range.return_value.execute.side_effect = [
        MagicMock(data=[{"id": "H-1:p1:c1"}, {"id": "H-1:p1:c2"}, {"id": "H-1:p9:c1"}]),
        MagicMock(data=[]),
    ]
    rows = [_chunk("H-1:p1:c1"), _chunk("H-1:p1:c2"), _chunk("H-1:p2:c1")]

    assert Repo(client).replace_handbook_chunks("H-1", rows, batch_size=2) == (3, 1)

    upserts = client.table.return_value.upsert.call_args_list
    assert [c.args[0] for c in upserts] == [rows[:2], rows[2:]]
    assert all(c.kwargs == {"on_conflict": "id"} for c in upserts)
    client.table.return_value.select.return_value.eq.assert_called_with("handbook_id", "H-1")
    client.table.return_value.delete.return_value.in_.assert_called_once_with("id", ["H-1:p9:c1"])


def test_replace_handbook_chunks_빈_목록_다른_문서_모르는_컬럼은_거부(client):
    r = Repo(client)
    with pytest.raises(ValueError, match="빈"):
        r.replace_handbook_chunks("H-1", [])
    with pytest.raises(ValueError, match="H-2"):
        r.replace_handbook_chunks("H-1", [_chunk("a"), _chunk("b", hid="H-2")])
    with pytest.raises(ValueError, match="secret"):
        r.replace_handbook_chunks("H-1", [{**_chunk("a"), "secret": 1}])
    client.table.assert_not_called()


def test_upsert_handbook_document(client):
    row = {"id": "H-1", "term": "2026-1", "title": "t", "file_sha256": "s", "page_count": 3}
    Repo(client).upsert_handbook_document(row)
    client.table.assert_called_once_with("fp_handbook_documents")
    client.table.return_value.upsert.assert_called_once_with(row, on_conflict="id")


def test_count_handbook_chunks는_문서와_모델로_센다(client):
    q = client.table.return_value.select.return_value
    q.eq.return_value.eq.return_value.execute.return_value = MagicMock(count=405, data=[])
    assert Repo(client).count_handbook_chunks("H-1", "m") == 405
    client.table.return_value.select.assert_called_once_with("id", count="exact", head=True)
    q.eq.assert_called_once_with("handbook_id", "H-1")
    q.eq.return_value.eq.assert_called_once_with("embed_model", "m")


def test_match_handbook_chunks는_fp_함수를_부른다(client):
    client.rpc.return_value.execute.return_value = MagicMock(data=[{"id": "H-1:p1:c1"}])
    rows = Repo(client).match_handbook_chunks([0.1, 0.2], handbook_id="H-1", embed_model="m", k=3)
    assert rows == [{"id": "H-1:p1:c1"}]
    client.rpc.assert_called_once_with(
        "fp_match_handbook_chunks",
        {"query_embedding": [0.1, 0.2], "match_count": 3, "doc_id": "H-1", "model": "m"},
    )
