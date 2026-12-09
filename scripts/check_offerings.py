"""2026-1(PLANNING_DATA_TERM) 개설강좌의 학과 코드 품질 점검 — 읽기 전용.

shared-contract.md §3: 2026-1 원천 xlsx에 개설학과코드 열이 없어 Compass가 학과명으로 매핑했으므로
`dept_code` 누락·이상 여부를 확인한다.

실행: uv run python -m scripts.check_offerings [--term 2026-1] [--out <보고서.md>]
"""

import argparse
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from core.config import load_local_settings
from core.repo import Repo, create_repo

COLUMNS = ("id", "course_code", "dept_code", "dept_name", "owner_dept_name", "completion_type")
FOCUS_KEYWORD = "데이터사이언스"
MAX_EXAMPLES = 15


class OfferingsReport(BaseModel):
    term: str
    total: int
    distinct_courses: int
    missing_dept_code: int
    missing_dept_code_names: list[tuple[str, int]]
    unknown_dept_codes: list[tuple[str, str, int]]  # (code, 대표 dept_name, 건수)
    multi_name_codes: list[tuple[str, list[str]]]
    name_mismatch: list[tuple[str, str, str]]  # (code, offerings.dept_name, departments.name)
    owner_differs: int
    focus_rows: list[tuple[str, str, str, int]]  # (dept_code, dept_name, owner_dept_name, 건수)
    completion_types: list[tuple[str, int]]


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def summarize(
    term: str, offerings: Iterable[Mapping[str, Any]], departments: Mapping[str, str]
) -> OfferingsReport:
    """개설강좌 행과 학과 코드→이름 매핑으로 점검 결과를 만든다 (DB 없이 테스트 가능)."""
    rows = list(offerings)
    missing = [r for r in rows if not _s(r.get("dept_code"))]
    names_by_code: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        if code := _s(r.get("dept_code")):
            names_by_code[code][_s(r.get("dept_name"))] += 1

    unknown = [
        (code, names.most_common(1)[0][0], sum(names.values()))
        for code, names in sorted(names_by_code.items())
        if code not in departments
    ]
    multi = [
        (code, sorted(names)) for code, names in sorted(names_by_code.items()) if len(names) > 1
    ]
    mismatch = sorted(
        {
            (code, name, departments[code])
            for code, names in names_by_code.items()
            if code in departments
            for name in names
            if name != departments[code]
        }
    )
    focus = Counter(
        (_s(r.get("dept_code")), _s(r.get("dept_name")), _s(r.get("owner_dept_name")))
        for r in rows
        if FOCUS_KEYWORD in _s(r.get("dept_name")) or FOCUS_KEYWORD in _s(r.get("owner_dept_name"))
    )
    return OfferingsReport(
        term=term,
        total=len(rows),
        distinct_courses=len({_s(r.get("course_code")) for r in rows}),
        missing_dept_code=len(missing),
        missing_dept_code_names=Counter(_s(r.get("dept_name")) for r in missing).most_common(),
        unknown_dept_codes=unknown,
        multi_name_codes=multi,
        name_mismatch=mismatch,
        owner_differs=sum(
            1
            for r in rows
            if (owner := _s(r.get("owner_dept_name"))) and owner != _s(r.get("dept_name"))
        ),
        focus_rows=[(*k, n) for k, n in sorted(focus.items())],
        completion_types=Counter(_s(r.get("completion_type")) for r in rows).most_common(),
    )


def render_markdown(rep: OfferingsReport) -> str:
    def table(header: str, rows: list[tuple], limit: int | None = MAX_EXAMPLES) -> list[str]:
        shown = rows if limit is None else rows[:limit]
        out = [header, "|" + "---|" * header.count("|", 1)]
        out += ["| " + " | ".join(str(c) for c in r) + " |" for r in shown]
        if limit is not None and len(rows) > limit:
            out.append(f"| … 외 {len(rows) - limit}건 |")
        return out

    lines = [
        f"# 개설강좌 학과 코드 점검 — {rep.term}",
        "",
        f"- 전체 분반: {rep.total:,} / 학수번호: {rep.distinct_courses:,}",
        f"- `dept_code` 비어 있음: {rep.missing_dept_code:,}",
        f"- `departments`에 없는 `dept_code`: {len(rep.unknown_dept_codes)}종",
        f"- 같은 `dept_code`에 학과명 여러 개: {len(rep.multi_name_codes)}종",
        f"- `dept_name` ≠ `departments.name`: {len(rep.name_mismatch)}쌍",
        f"- `owner_dept_name` ≠ `dept_name`: {rep.owner_differs:,}행",
        "",
        f"## '{FOCUS_KEYWORD}' 관련 분반",
        *table("| dept_code | dept_name | owner_dept_name | 분반 수 |", rep.focus_rows, None),
        "",
        "## dept_code 비어 있는 행의 학과명",
        *table("| dept_name | 분반 수 |", rep.missing_dept_code_names),
        "",
        "## departments에 없는 dept_code",
        *table("| dept_code | 대표 dept_name | 분반 수 |", rep.unknown_dept_codes),
        "",
        "## dept_name과 departments.name 불일치",
        *table("| dept_code | offerings.dept_name | departments.name |", rep.name_mismatch),
        "",
        "## 같은 dept_code의 학과명 여러 개",
        *table(
            "| dept_code | 학과명들 |",
            [(c, ", ".join(n)) for c, n in rep.multi_name_codes],
        ),
        "",
        "## 이수구분 분포",
        *table("| completion_type | 분반 수 |", rep.completion_types, None),
        "",
    ]
    return "\n".join(lines)


def run(repo: Repo, term: str) -> OfferingsReport:
    departments = {d.code: d.name for d in repo.list_departments()}
    return summarize(term, repo.list_offerings(term, COLUMNS), departments)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--term", help="기본값: PLANNING_DATA_TERM")
    parser.add_argument("--out", type=Path, help="마크다운 보고서 저장 경로")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔(cp949) 대응

    s = load_local_settings()
    if not s.has_supabase:
        raise SystemExit("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다 (.streamlit/secrets.toml)")
    repo = create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())
    md = render_markdown(run(repo, args.term or s.PLANNING_DATA_TERM))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"저장: {args.out}")
    else:
        print(md)


if __name__ == "__main__":
    main()
