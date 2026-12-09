"""성적 엑셀(학사정보시스템 '기이수성적조회') 파싱.

- 머리글 행은 처음 몇 행 안에서 '학수번호'·'교과목명'이 있는 행으로 찾는다.
- 이름·학번 등 개인정보 열은 값을 읽지 않고 버린다(열 이름만 알린다).
- 성적 원본 행을 로그에 남기지 않는다. 경고 문구는 화면에만 보여 준다.
- 재수강하면 이전 성적이 삭제되는 것이 원칙(수강편람 p33)이라 중복은 드물다. 중복이 있으면 최신 성적만 인정한다.
"""

import zipfile
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from core.completion import is_ambiguous, normalize_completion_type
from core.models import (
    DEFAULT_PROGRAM_YEARS,
    KNOWN_GRADES,
    CompletionType,
    Grading,
    ParseResult,
    Standing,
    TermSeason,
    TranscriptRow,
)

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
HEADER_SCAN_ROWS = 10

# 머리글 → 필드
COLUMN_ALIASES: dict[str, str] = {
    "년도": "year",
    "연도": "year",
    "학기": "season",
    "학수번호": "course_code",
    "교과목명": "course_name",
    "이수구분": "completion_type_raw",
    "선택영역": "area",
    "학점": "credits",
    "평가방식": "grading",
    "등급": "grade",
    "평점": "grade_point",
    "개설학과코드": "offering_dept_code",
}
REQUIRED_FIELDS = (
    "year",
    "season",
    "course_code",
    "course_name",
    "completion_type_raw",
    "credits",
    "grade",
)
# 이 문자열이 들어간 머리글은 개인정보로 보고 값을 읽지 않는다
PERSONAL_HEADER_KEYWORDS = (
    "이름",
    "성명",
    "학번",
    "생년월일",
    "주민",
    "연락처",
    "전화",
    "휴대",
    "이메일",
    "주소",
)

SEASON_ALIASES: dict[str, TermSeason] = {
    "1학기": TermSeason.FIRST,
    "1": TermSeason.FIRST,
    "2학기": TermSeason.SECOND,
    "2": TermSeason.SECOND,
    "여름학기": TermSeason.SUMMER,
    "하계계절학기": TermSeason.SUMMER,
    "하계": TermSeason.SUMMER,
    "겨울학기": TermSeason.WINTER,
    "동계계절학기": TermSeason.WINTER,
    "동계": TermSeason.WINTER,
}


class TranscriptError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 파싱 실패 사유."""


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _key(v: Any) -> str:
    return "".join(_text(v).split())


def _decimal(v: Any) -> Decimal | None:
    t = _text(v)
    if not t:
        return None
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def _load_rows(data: bytes) -> list[tuple[Any, ...]]:
    if len(data) > MAX_FILE_BYTES:
        raise TranscriptError(f"파일이 너무 큽니다({MAX_FILE_BYTES // 1024 // 1024}MB 이하).")
    try:
        wb = load_workbook(BytesIO(data), read_only=False, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError) as e:
        raise TranscriptError("엑셀(.xlsx) 파일을 읽을 수 없습니다.") from e
    ws = wb.worksheets[0]
    return [tuple(r) for r in ws.iter_rows(values_only=True)]


def _find_header(rows: list[tuple[Any, ...]]) -> int:
    for i, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        keys = {_key(c) for c in row}
        if "학수번호" in keys and "교과목명" in keys:
            return i
    raise TranscriptError(
        "머리글('학수번호', '교과목명')을 찾지 못했습니다. 기이수성적조회 엑셀인지 확인하세요."
    )


def parse(data: bytes) -> ParseResult:
    """성적 엑셀 바이트 → ParseResult. 학수번호 DB 대조는 `apply_course_matches`로 따로 한다."""
    rows = _load_rows(data)
    h = _find_header(rows)
    header = [_key(c) for c in rows[h]]

    col: dict[str, int] = {}
    dropped: list[str] = []
    for i, name in enumerate(header):
        if any(k in name for k in PERSONAL_HEADER_KEYWORDS):
            dropped.append(name)
        elif (field := COLUMN_ALIASES.get(name)) and field not in col:
            col[field] = i
    missing = [f for f in REQUIRED_FIELDS if f not in col]
    if missing:
        names = {v: k for k, v in reversed(COLUMN_ALIASES.items())}
        raise TranscriptError("필수 열이 없습니다: " + ", ".join(names[f] for f in missing))

    body = rows[h + 1 :]
    if len(body) > MAX_ROWS:
        raise TranscriptError(f"행이 너무 많습니다({MAX_ROWS}행 이하).")

    def cell(r: tuple[Any, ...], field: str) -> Any:
        i = col.get(field)
        return r[i] if i is not None and i < len(r) else None

    out: list[TranscriptRow] = []
    warnings: list[str] = []
    skipped: list[int] = []
    unknown_types: set[str] = set()
    unknown_grades: set[str] = set()
    ambiguous = 0

    for n, r in enumerate(body, start=h + 2):  # 엑셀 행 번호
        code = _text(cell(r, "course_code"))
        if not code:
            continue  # 빈 행·합계 행
        season = SEASON_ALIASES.get(_key(cell(r, "season")))
        year = _decimal(cell(r, "year"))
        credits = _decimal(cell(r, "credits"))
        if season is None or year is None or credits is None:
            skipped.append(n)
            continue
        raw_type = _text(cell(r, "completion_type_raw"))
        ctype = normalize_completion_type(raw_type)
        if ctype is CompletionType.UNKNOWN:
            unknown_types.add(raw_type or "(빈 값)")
        if is_ambiguous(raw_type):
            ambiguous += 1
        grade = _key(cell(r, "grade")).upper()
        if grade not in KNOWN_GRADES:
            unknown_grades.add(grade or "(빈 값)")
        grading_raw = _key(cell(r, "grading")).upper()
        if grading_raw in ("P/NP", "PNP", "P"):
            grading = Grading.PASS_FAIL
        elif grading_raw == "GRADE":
            grading = Grading.GRADE
        else:
            grading = Grading.PASS_FAIL if grade in ("P", "NP") else Grading.GRADE
        out.append(
            TranscriptRow(
                year=int(year),
                season=season,
                course_code=code,
                course_name=_text(cell(r, "course_name")),
                completion_type_raw=raw_type,
                completion_type=ctype,
                area=_text(cell(r, "area")) or None,
                credits=credits,
                grading=grading,
                grade=grade,
                grade_point=_decimal(cell(r, "grade_point")),
                offering_dept_code=_text(cell(r, "offering_dept_code")) or None,
            )
        )

    if not out:
        raise TranscriptError("성적 행이 없습니다.")
    if dropped:
        warnings.append(f"개인정보로 보이는 열 {len(dropped)}개는 읽지 않고 버렸습니다.")
    if skipped:
        warnings.append(
            f"연도·학기·학점을 읽을 수 없어 건너뛴 행: {', '.join(map(str, skipped))}행"
        )
    if unknown_types:
        warnings.append(
            "알 수 없는 이수구분(졸업요건 계산에서 제외): " + ", ".join(sorted(unknown_types))
        )
    if unknown_grades:
        warnings.append("알 수 없는 등급(학점 미인정 처리): " + ", ".join(sorted(unknown_grades)))
    if ambiguous:
        warnings.append(
            f"이수구분이 '교양'으로만 적힌 {ambiguous}과목은 교양선택으로 계산합니다. 학과에 확인하세요."
        )
    warnings += _mark_superseded(out)
    return ParseResult(rows=out, warnings=warnings, dropped_columns=dropped)


def _mark_superseded(rows: list[TranscriptRow]) -> list[str]:
    by_code: dict[str, list[TranscriptRow]] = defaultdict(list)
    for r in rows:
        by_code[r.course_code].append(r)
    dup = []
    for code, rs in by_code.items():
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: r.sort_key)
        for old in rs[:-1]:
            old.superseded = True
        dup.append(f"{code} {rs[-1].course_name}")
    if not dup:
        return []
    return ["같은 학수번호가 여러 번 있어 가장 최근 성적만 인정합니다: " + ", ".join(sorted(dup))]


def apply_course_matches(result: ParseResult, known_codes: Iterable[str]) -> ParseResult:
    """교과목 DB(courses)에 있는 학수번호 집합으로 매칭 안 된 학수번호·외부 인정 학점을 표시한다."""
    known = set(known_codes)
    unmatched = sorted({r.course_code for r in result.rows} - known)
    external = 0
    for r in result.rows:
        r.external = r.course_code in unmatched and r.offering_dept_code is None
        external += r.external
    result.unmatched_codes = unmatched
    other = [c for c in unmatched if not any(r.external for r in result.rows if r.course_code == c)]
    if external:
        result.warnings.append(
            f"개설학과가 없고 교과목 DB에 없는 {external}과목은 외부 인정 학점(교환·학점교류 등)으로 처리합니다."
        )
    if other:
        result.warnings.append("교과목 DB에서 찾지 못한 학수번호: " + ", ".join(other))
    return result


def suggest_standing(
    rows: Iterable[TranscriptRow],
    transfer_grade: int | None = None,
    program_years: int = DEFAULT_PROGRAM_YEARS,
) -> Standing:
    """다음 정규학기 학년 제안. 정규학기(1·2학기) 수만 센다(계절학기 제외).

    편입생은 편입 학년 이전 학기를 이수한 것으로 본다. 이수 학기가 수업연한의 2배 이상이면
    수업연한 초과자(초과학기생)로 보고 학년은 수업연한으로 둔다(수강편람 p6·p33).
    """
    rows = list(rows)
    done = completed_regular_terms(rows) + ((transfer_grade - 1) * 2 if transfer_grade else 0)
    return Standing(
        grade=max(1, min(program_years, done // 2 + 1)),
        extra_semester=done >= program_years * 2,
        completed_regular_terms=completed_regular_terms(rows),
    )


def completed_regular_terms(rows: Iterable[TranscriptRow]) -> int:
    return len({(r.year, r.season) for r in rows if r.season.is_regular})
