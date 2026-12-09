"""Supabase 접근 — 이 서비스의 유일한 DB 출입구.

규칙 (CLAUDE.md "DB 규칙", docs/shared-contract.md):
- 기존(Compass) 테이블은 `READ_TABLES`에 있는 것만 SELECT한다. 변경·DDL 금지.
- 쓰기는 `fp_` 접두사 테이블만. 개인정보 테이블은 읽지도 않는다.
- `select("*")` 금지 — 컬럼은 `COLUMNS`에 명시한 것만 쓴다.

secret key는 RLS를 우회하는 전체 권한이므로 이 모듈의 검사가 기존 서비스를 지키는 장치다.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from pydantic import BaseModel

FP_PREFIX = "fp_"
PAGE_SIZE = 1000

# shared-contract.md §2와 일치해야 한다.
SHARED_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "departments": ("code", "name", "college"),
    "courses": (
        "course_code",
        "name",
        "name_en",
        "credits",
        "theory_hours",
        "lab_hours",
        "overview",
        "objectives",
        "latest_term",
    ),
    "course_offerings": (
        "id",
        "term",
        "course_code",
        "dept_code",
        "dept_name",
        "owner_dept_name",
        "section",
        "completion_type",
        "grade_year",
        "credits",
        "class_type",
        "lecture_type",
        "cyber_type",
        "language",
        "liberal_domain",
        "schedule",
        "schedule_raw",
        "room",
        "professor",
        "notes",
    ),
    "course_prerequisites": ("course_code", "prereq_code", "kind", "source"),
    "course_syllabi": (
        "term",
        "course_code",
        "course_name",
        "target_desc",
        "prerequisites_raw",
        "objectives",
        "grading_type",
        "grading",
        "weekly",
    ),
}

# 이 서비스 소유 fp_ 테이블 (data-schema.md, sql/). 마일스톤마다 SQL을 적용하며 추가한다.
FP_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "fp_schema_migrations": ("version", "name", "applied_at"),
    "fp_graduation_rules": (
        "id",
        "dept_code",
        "admission_from",
        "admission_to",
        "program_years",
        "rule",
        "source_pages",
        "handbook_id",
        "verified_by",
        "rule_version",
        "created_at",
    ),
}
COLUMNS: Mapping[str, tuple[str, ...]] = {**SHARED_COLUMNS, **FP_COLUMNS}

# 기존(Compass) 테이블 중 읽기 허용
SHARED_READ_TABLES: frozenset[str] = frozenset(SHARED_COLUMNS)
FP_TABLES: frozenset[str] = frozenset(FP_COLUMNS)

READ_TABLES: frozenset[str] = SHARED_READ_TABLES | FP_TABLES
WRITE_TABLES: frozenset[str] = FP_TABLES

# 어떤 경우에도 접근하지 않는 개인정보 테이블 (접두사 포함).
PRIVATE_TABLES: frozenset[str] = frozenset({"users", "auth_sessions", "course_import_previews"})
PRIVATE_PREFIXES: tuple[str, ...] = ("user_", "auth.")


class ForbiddenTableError(PermissionError):
    """허용 목록 밖 테이블 접근 또는 fp_가 아닌 테이블 쓰기."""


class Department(BaseModel):
    code: str
    name: str
    college: str | None = None


class SupabaseLike(Protocol):
    """테스트에서 mock으로 대체할 수 있게 쓰는 부분만 정의."""

    def table(self, table_name: str) -> Any: ...


def _is_private(table: str) -> bool:
    return table in PRIVATE_TABLES or table.startswith(PRIVATE_PREFIXES)


def check_read(table: str) -> None:
    if _is_private(table):
        raise ForbiddenTableError(f"개인정보 테이블은 읽지 않는다: {table}")
    if table not in READ_TABLES:
        raise ForbiddenTableError(f"읽기 허용 목록에 없는 테이블: {table}")


def check_write(table: str) -> None:
    if not table.startswith(FP_PREFIX):
        raise ForbiddenTableError(f"기존 테이블은 쓰지 않는다(fp_ 테이블만 쓰기 가능): {table}")
    if table not in WRITE_TABLES:
        raise ForbiddenTableError(f"쓰기 허용 목록에 없는 테이블: {table}")


def _columns(table: str, columns: tuple[str, ...] | None = None) -> str:
    allowed = COLUMNS.get(table)
    if columns is None:
        if allowed is None:
            raise ValueError(f"{table}: 조회 컬럼을 명시해야 한다")
        columns = allowed
    if not columns or "*" in columns:
        raise ValueError("select('*') 금지 — 컬럼을 명시한다")
    if allowed is not None and (unknown := set(columns) - set(allowed)):
        raise ValueError(f"{table}: 읽기 계약에 없는 컬럼 {sorted(unknown)}")
    return ",".join(columns)


class Repo:
    def __init__(self, client: SupabaseLike) -> None:
        self._client = client

    # --- 출입구: 모든 쿼리는 이 두 메서드를 거친다 ---
    def _select(self, table: str, columns: tuple[str, ...] | None = None, **kwargs: Any) -> Any:
        check_read(table)
        return self._client.table(table).select(_columns(table, columns), **kwargs)

    def _writer(self, table: str) -> Any:
        check_write(table)
        return self._client.table(table)

    # --- 조회 ---
    def count_offerings(self, term: str) -> int:
        """해당 학기 개설강좌(분반) 수. 행은 받지 않고 건수만 받는다."""
        resp = (
            self._select("course_offerings", ("id",), count="exact", head=True)
            .eq("term", term)
            .execute()
        )
        return int(resp.count or 0)

    def list_departments(self) -> list[Department]:
        resp = self._select("departments").order("name").execute()
        return [Department.model_validate(row) for row in resp.data]

    def list_offerings(
        self, term: str, columns: tuple[str, ...], page_size: int = PAGE_SIZE
    ) -> list[dict[str, Any]]:
        """해당 학기 개설강좌 전체를 id 순으로 나눠 받는다(PostgREST 응답 행 수 한도 대응)."""
        rows: list[dict[str, Any]] = []
        while True:
            page = (
                self._select("course_offerings", columns)
                .eq("term", term)
                .order("id")
                .range(len(rows), len(rows) + page_size - 1)
                .execute()
                .data
            )
            if not page:
                return rows
            rows.extend(page)

    def existing_course_codes(self, codes: Iterable[str], chunk: int = 200) -> set[str]:
        """주어진 학수번호 중 courses에 있는 것."""
        wanted = sorted(set(codes))
        found: set[str] = set()
        for i in range(0, len(wanted), chunk):
            part = wanted[i : i + chunk]
            data = self._select("courses", ("course_code",)).in_("course_code", part).execute().data
            found |= {row["course_code"] for row in data}
        return found

    def list_courses(
        self,
        codes: Iterable[str],
        columns: tuple[str, ...] = ("course_code", "name", "credits"),
        chunk: int = 200,
    ) -> list[dict[str, Any]]:
        wanted = sorted(set(codes))
        rows: list[dict[str, Any]] = []
        for i in range(0, len(wanted), chunk):
            rows += (
                self._select("courses", columns)
                .in_("course_code", wanted[i : i + chunk])
                .execute()
                .data
            )
        return rows

    # --- fp_graduation_rules ---
    def list_rule_scope(self) -> list[dict[str, Any]]:
        """지원 범위 계산용 (rule 본문 없이)."""
        cols = ("id", "dept_code", "admission_from", "admission_to", "program_years")
        return list(self._select("fp_graduation_rules", cols).execute().data)

    def get_rule(self, dept_code: str, admission_year: int) -> dict[str, Any] | None:
        data = (
            self._select("fp_graduation_rules", ("id", "rule"))
            .eq("dept_code", dept_code)
            .lte("admission_from", admission_year)
            .gte("admission_to", admission_year)
            .execute()
            .data
        )
        return data[0]["rule"] if data else None

    def upsert_rules(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        if unknown := {k for r in rows for k in r} - set(COLUMNS["fp_graduation_rules"]):
            raise ValueError(f"fp_graduation_rules에 없는 컬럼: {sorted(unknown)}")
        self._writer("fp_graduation_rules").upsert(rows, on_conflict="id").execute()
        return len(rows)

    def fetch_sample(self, table: str, limit: int = 1) -> list[dict[str, Any]]:
        """계약 테스트용: 계약 컬럼 전체로 몇 행 조회."""
        return list(self._select(table).limit(limit).execute().data)


def create_repo(url: str, secret_key: str) -> Repo:
    """실제 Supabase 클라이언트로 Repo를 만든다. 키는 로그·에러에 출력하지 않는다."""
    from supabase import create_client

    return Repo(create_client(url, secret_key))
