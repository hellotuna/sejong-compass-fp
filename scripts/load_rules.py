"""data/rules/*.json 졸업요건 규칙을 검증하고 fp_graduation_rules에 적재한다.

기본은 dry-run(검증·요약만). `--apply`일 때만 DB에 upsert한다.
사람 검수(verified_by)가 없는 규칙은 적재하지 않는다.

실행: uv run python -m scripts.load_rules [--apply] [--dir data/rules]
"""

import argparse
import sys
from pathlib import Path

from core.config import load_local_settings
from core.repo import create_repo
from core.rules import RULES_DIR, GraduationRule, load_rule_files, to_db_row


def split_verified(
    rules: list[GraduationRule],
) -> tuple[list[GraduationRule], list[GraduationRule]]:
    ok = [r for r in rules if r.verified_by]
    return ok, [r for r in rules if not r.verified_by]


def summary(rules: list[GraduationRule]) -> str:
    lines = [
        "| id | 학과 | 입학년도 | 수업연한 | 졸업학점 | 버킷 | 검수 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rules:
        lines.append(
            f"| {r.id} | {r.dept_code} {r.dept_name} | {r.admission_from}~{r.admission_to} | "
            f"{r.program_years} | {r.total_credits} | {len(r.buckets)} | {r.verified_by or '미검수'} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="DB에 upsert (기본: dry-run)")
    parser.add_argument("--dir", type=Path, default=RULES_DIR)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    rules = load_rule_files(args.dir)
    print(summary(rules))
    ok, unverified = split_verified(rules)
    if unverified:
        print(f"\n미검수 규칙은 적재하지 않습니다: {', '.join(r.id for r in unverified)}")
    if not args.apply:
        print(f"\ndry-run: 적재 대상 {len(ok)}개. 적재하려면 --apply")
        return 0

    s = load_local_settings()
    if not s.has_supabase:
        raise SystemExit("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다 (.streamlit/secrets.toml)")
    repo = create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())
    n = repo.upsert_rules([to_db_row(r) for r in ok])
    print(f"\n적재 완료: {n}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
