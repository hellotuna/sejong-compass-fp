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
    "fp_handbook_documents": (
        "id",
        "term",
        "title",
        "file_name",
        "file_sha256",
        "page_count",
        "published_url",
        "ingested_at",
    ),
    "fp_handbook_chunks": (
        "id",
        "handbook_id",
        "page_start",
        "page_end",
        "section_path",
        "kind",
        "content",
        "embedding",
        "embed_model",
        "created_at",
    ),
    "fp_course_embeddings": (
        "course_code",
        "embed_model",
        "source_hash",
        "embedding",
        "created_at",
    ),
}
COLUMNS: Mapping[str, tuple[str, ...]] = {**SHARED_COLUMNS, **FP_COLUMNS}

# 이 서비스가 만든 fp_ 함수 중 rpc()로 부를 수 있는 것 (sql/)
RPC_FUNCTIONS: frozenset[str] = frozenset({"fp_match_handbook_chunks", "fp_match_courses"})
VECTOR_DIM = 1536  # sql/fp_0003의 public.vector(1536)과 같아야 한다 (설정 EMBEDDING_DIM)
WRITE_BATCH = 50  # 임베딩 행(1536차원 ≈ 15KB)을 한 요청에 보내는 수

# 기존(Compass) 테이블 중 읽기 허용
SHARED_READ_TABLES: frozenset[str] = frozenset(SHARED_COLUMNS)
FP_TABLES: frozenset[str] = frozenset(FP_COLUMNS)

READ_TABLES: frozenset[str] = SHARED_READ_TABLES | FP_TABLES
WRITE_TABLES: frozenset[str] = FP_TABLES

# 어떤 경우에도 접근하지 않는 개인정보 테이블 (접두사 포함).
PRIVATE_TABLES: frozenset[str] = frozenset({"users", "auth_sessions", "course_import_previews"})
PRIVATE_PREFIXES: tuple[str, ...] = ("user_", "auth.")


class ForbiddenTableError(PermissionError):
    """허용 목록 밖 테이블 접근, fp_가 아닌 테이블 쓰기, 허용 목록 밖 함수 호출."""


class Department(BaseModel):
    code: str
    name: str
    college: str | None = None


class SupabaseLike(Protocol):
    """테스트에서 mock으로 대체할 수 있게 쓰는 부분만 정의."""

    def table(self, table_name: str) -> Any: ...

    def rpc(self, fn: str, params: dict[str, Any] | None = None) -> Any: ...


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


def check_rpc(fn: str) -> None:
    if not fn.startswith(FP_PREFIX) or fn not in RPC_FUNCTIONS:
        raise ForbiddenTableError(f"호출 허용 목록에 없는 함수: {fn}")


def _check_row_columns(table: str, rows: Iterable[Mapping[str, Any]]) -> None:
    if unknown := {k for r in rows for k in r} - set(COLUMNS[table]):
        raise ValueError(f"{table}에 없는 컬럼: {sorted(unknown)}")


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

    def _rpc(self, fn: str, params: dict[str, Any]) -> Any:
        check_rpc(fn)
        return self._client.rpc(fn, params)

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

    def list_prerequisites(self, page_size: int = PAGE_SIZE) -> dict[str, list[str]]:
        """학수번호 → 필수 선수과목 학수번호."""
        out: dict[str, list[str]] = {}
        n = 0
        while True:
            page = (
                self._select("course_prerequisites", ("course_code", "prereq_code"))
                .eq("kind", "REQUIRED")
                .order("course_code")
                .order("prereq_code")
                .range(n, n + page_size - 1)
                .execute()
                .data
            )
            if not page:
                return out
            n += len(page)
            for row in page:
                out.setdefault(row["course_code"], []).append(row["prereq_code"])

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
        _check_row_columns("fp_graduation_rules", rows)
        self._writer("fp_graduation_rules").upsert(rows, on_conflict="id").execute()
        return len(rows)

    # --- fp_handbook_* (수강편람 RAG) ---
    def upsert_handbook_document(self, row: dict[str, Any]) -> None:
        _check_row_columns("fp_handbook_documents", [row])
        self._writer("fp_handbook_documents").upsert(row, on_conflict="id").execute()

    def handbook_chunk_ids(self, handbook_id: str, page_size: int = PAGE_SIZE) -> set[str]:
        ids: list[str] = []
        while True:
            page = (
                self._select("fp_handbook_chunks", ("id",))
                .eq("handbook_id", handbook_id)
                .order("id")
                .range(len(ids), len(ids) + page_size - 1)
                .execute()
                .data
            )
            if not page:
                return set(ids)
            ids += [row["id"] for row in page]

    def replace_handbook_chunks(
        self, handbook_id: str, rows: list[dict[str, Any]], batch_size: int = WRITE_BATCH
    ) -> tuple[int, int]:
        """문서의 청크를 rows로 바꾼다: id로 upsert한 뒤 rows에 없는 옛 청크를 지운다.

        돌려주는 값: (upsert한 행 수, 지운 행 수). 중간에 실패해도 검색이 빈 결과가 되지 않게
        지우기를 마지막에 한다.
        """
        if not rows:
            raise ValueError("빈 청크 목록으로 바꾸지 않는다")
        if others := {r.get("handbook_id") for r in rows} - {handbook_id}:
            raise ValueError(f"다른 문서의 청크가 섞여 있다: {sorted(map(str, others))}")
        _check_row_columns("fp_handbook_chunks", rows)
        for i in range(0, len(rows), batch_size):
            batch = rows[i : i + batch_size]
            self._writer("fp_handbook_chunks").upsert(batch, on_conflict="id").execute()
        stale = sorted(self.handbook_chunk_ids(handbook_id) - {r["id"] for r in rows})
        for i in range(0, len(stale), batch_size):
            self._writer("fp_handbook_chunks").delete().in_(
                "id", stale[i : i + batch_size]
            ).execute()
        return len(rows), len(stale)

    def count_handbook_chunks(self, handbook_id: str, embed_model: str) -> int:
        resp = (
            self._select("fp_handbook_chunks", ("id",), count="exact", head=True)
            .eq("handbook_id", handbook_id)
            .eq("embed_model", embed_model)
            .execute()
        )
        return int(resp.count or 0)

    def match_handbook_chunks(
        self, embedding: list[float], *, handbook_id: str, embed_model: str, k: int
    ) -> list[dict[str, Any]]:
        """질문 임베딩과 가까운 청크 k개 (fp_match_handbook_chunks, 같은 임베딩 모델 청크만)."""
        params = {
            "query_embedding": embedding,
            "match_count": k,
            "doc_id": handbook_id,
            "model": embed_model,
        }
        return list(self._rpc("fp_match_handbook_chunks", params).execute().data)

    # --- fp_course_embeddings (관심 분야 검색) ---
    def course_embedding_hashes(
        self, embed_model: str, page_size: int = PAGE_SIZE
    ) -> dict[str, str]:
        """학수번호 → 적재된 임베딩의 원문 해시."""
        out: dict[str, str] = {}
        while True:
            page = (
                self._select("fp_course_embeddings", ("course_code", "source_hash"))
                .eq("embed_model", embed_model)
                .order("course_code")
                .range(len(out), len(out) + page_size - 1)
                .execute()
                .data
            )
            if not page:
                return out
            out |= {row["course_code"]: row["source_hash"] for row in page}

    def upsert_course_embeddings(self, rows: list[dict[str, Any]]) -> int:
        if not rows:
            return 0
        _check_row_columns("fp_course_embeddings", rows)
        self._writer("fp_course_embeddings").upsert(
            rows, on_conflict="course_code,embed_model"
        ).execute()
        return len(rows)

    def match_courses(
        self,
        embedding: list[float],
        *,
        embed_model: str,
        k: int,
        restrict_to: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """관심 분야 임베딩과 가까운 과목 k개. restrict_to가 있으면 그 학수번호 안에서만."""
        params = {
            "query_embedding": embedding,
            "match_count": k,
            "model": embed_model,
            "restrict_codes": restrict_to,
        }
        return list(self._rpc("fp_match_courses", params).execute().data)

    def fetch_sample(self, table: str, limit: int = 1) -> list[dict[str, Any]]:
        """계약 테스트용: 계약 컬럼 전체로 몇 행 조회."""
        return list(self._select(table).limit(limit).execute().data)


def create_repo(url: str, secret_key: str) -> Repo:
    """실제 Supabase 클라이언트로 Repo를 만든다. 키는 로그·에러에 출력하지 않는다."""
    from supabase import create_client

    return Repo(create_client(url, secret_key))
