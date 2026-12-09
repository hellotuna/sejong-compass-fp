"""전공필수·전공기초 과목 초안 — 개설강좌(course_offerings)에서 뽑는다. 읽기 전용.

수강편람·홈페이지에 학과 전공필수 과목 목록이 없어(decisions 2026-12-09) 개설강좌의 이수구분으로 초안을 만들고
사람이 학사정보시스템 교과과정 조회 등으로 검수한다. 개설강좌는 '현재 개설' 기준이라 입학년도별 차이는 검수 때 반영한다.

shared-contract 예외: 이 1회성 스크립트만 PLANNING_DATA_TERM 외 학기도 읽는다(--terms).

실행: uv run python -m scripts.draft_major_required --out docs/reports/major-required-draft.md
"""

import argparse
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from core.completion import normalize_completion_type
from core.config import load_local_settings
from core.models import CompletionType
from core.repo import Repo, create_repo

DEFAULT_TERMS = ("2025-W", "2026-1", "2026-S", "2026-2")
DEFAULT_DEPT_CODES = ("3225", "3516")
OWNER_KEYWORD = "데이터사이언스"
TARGET_TYPES = (CompletionType.MAJOR_REQUIRED, CompletionType.MAJOR_BASIC)
COLUMNS = (
    "term",
    "course_code",
    "dept_code",
    "owner_dept_name",
    "completion_type",
    "grade_year",
    "credits",
)


def select_rows(
    offerings: Iterable[Mapping[str, Any]], dept_codes: Iterable[str]
) -> list[Mapping[str, Any]]:
    codes = set(dept_codes)
    return [
        r
        for r in offerings
        if (r.get("dept_code") in codes or OWNER_KEYWORD in (r.get("owner_dept_name") or ""))
        and normalize_completion_type(r.get("completion_type")) in TARGET_TYPES
    ]


def aggregate(rows: Iterable[Mapping[str, Any]], names: Mapping[str, str]) -> list[dict[str, Any]]:
    """학수번호와 이수구분 단위로 묶는다."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        ctype = normalize_completion_type(r.get("completion_type")).value
        g = groups.setdefault(
            (r["course_code"], ctype),
            {"course_code": r["course_code"], "completion_type": ctype, "terms": set(),
             "grade_years": set(), "dept_codes": set(), "credits": set(), "sections": 0},
        )  # fmt: skip
        g["terms"].add(r.get("term"))
        g["grade_years"].add(str(r.get("grade_year") or "?"))
        g["dept_codes"].add(r.get("dept_code"))
        g["credits"].add(str(r.get("credits")))
        g["sections"] += 1
    out = []
    for g in groups.values():
        out.append({**g, "name": names.get(g["course_code"], "(courses에 없음)")})
    out.sort(key=lambda g: (g["completion_type"], min(g["grade_years"]), g["name"]))
    return out


def render_markdown(
    items: list[dict[str, Any]], terms: Iterable[str], dept_codes: Iterable[str]
) -> str:
    lines = [
        "# 전공필수·전공기초 과목 초안 (개설강좌 기준)",
        "",
        f"- 학기: {', '.join(terms)} / 학과 코드: {', '.join(dept_codes)} + 관리학과명에 '{OWNER_KEYWORD}'",
        "- **검수 필요**: 개설강좌의 이수구분은 현재 교육과정 기준이다. 입학년도별 전공필수는 학사정보시스템 교과과정 조회로 확인한다.",
        "",
    ]
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_type[it["completion_type"]].append(it)
    for ctype, its in by_type.items():
        lines += [
            f"## {ctype} ({len(its)}과목)",
            "",
            "| 학수번호 | 과목명 | 학점 | 학년 | 개설 학기 | 학과 코드 | 분반 |",
            "|---|---|---|---|---|---|---|",
        ]
        for it in its:
            lines.append(
                f"| {it['course_code']} | {it['name']} | {'/'.join(sorted(it['credits']))} | "
                f"{'/'.join(sorted(it['grade_years']))} | {', '.join(sorted(it['terms']))} | "
                f"{', '.join(sorted(it['dept_codes']))} | {it['sections']} |"
            )
        lines.append("")
    return "\n".join(lines)


def run(repo: Repo, terms: Iterable[str], dept_codes: Iterable[str]) -> list[dict[str, Any]]:
    rows = [r for t in terms for r in select_rows(repo.list_offerings(t, COLUMNS), dept_codes)]
    names = {
        c["course_code"]: c["name"] for c in repo.list_courses({r["course_code"] for r in rows})
    }
    return aggregate(rows, names)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--terms", default=",".join(DEFAULT_TERMS))
    parser.add_argument("--depts", default=",".join(DEFAULT_DEPT_CODES))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    terms, depts = args.terms.split(","), args.depts.split(",")

    s = load_local_settings()
    if not s.has_supabase:
        raise SystemExit("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다 (.streamlit/secrets.toml)")
    repo = create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())
    md = render_markdown(run(repo, terms, depts), terms, depts)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"저장: {args.out}")
    else:
        print(md)


if __name__ == "__main__":
    main()
