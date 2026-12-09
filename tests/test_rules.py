import json

import pytest
from pydantic import ValidationError

from core.rules import (
    GraduationRule,
    RuleSetError,
    check_rule_set,
    load_rule_files,
    scope_from_rows,
    scope_from_rules,
    to_db_row,
)
from tests.rule_factory import make_rule


def test_가짜_규칙_검증_통과():
    r = GraduationRule.model_validate(make_rule())
    assert r.years == [2026]
    assert r.source_pages == [3, 4, 5]
    assert len(r.certifications) == 3 and r.certifications_required == 2


@pytest.mark.parametrize(
    "over",
    [
        {"id": "test-2026"},
        {"admission_from": 2027},
        {"program_years": 6},
        {"sources": []},
        {"sources": [{"note": "근거 없음"}]},
        {"major_dept_codes": []},
        {"certifications_required": 4},
        {"total_credits": "20"},
    ],
)
def test_잘못된_규칙은_실패(over):
    with pytest.raises(ValidationError):
        GraduationRule.model_validate(make_rule(**over))


def test_버킷_key_중복은_실패():
    rule = make_rule()
    rule["buckets"].append(rule["buckets"][0])
    with pytest.raises(ValidationError, match="중복"):
        GraduationRule.model_validate(rule)


def test_다전공이_없는_버킷을_가리키면_실패():
    rule = make_rule()
    rule["second_majors"][0]["primary_min_credits"] = {"NOPE": "1"}
    with pytest.raises(ValidationError, match="NOPE"):
        GraduationRule.model_validate(rule)


def test_버킷에_근거가_없으면_실패():
    rule = make_rule()
    rule["buckets"][0]["sources"] = []
    with pytest.raises(ValidationError):
        GraduationRule.model_validate(rule)


def write(tmp_path, *rules):
    for r in rules:
        (tmp_path / f"{r['id']}.json").write_text(
            json.dumps(r, ensure_ascii=False), encoding="utf-8"
        )


def test_파일에서_읽는다(tmp_path):
    write(tmp_path, make_rule(), make_rule(id="TEST-2025", admission_from=2025, admission_to=2025))
    assert [r.id for r in load_rule_files(tmp_path)] == ["TEST-2025", "TEST-2026"]


def test_파일명과_id가_다르면_실패(tmp_path):
    (tmp_path / "OTHER-2026.json").write_text(json.dumps(make_rule()), encoding="utf-8")
    with pytest.raises(RuleSetError, match="파일명"):
        load_rule_files(tmp_path)


def test_같은_학과_입학년도_겹치면_실패():
    a = GraduationRule.model_validate(make_rule(admission_from=2024, admission_to=2026))
    b = GraduationRule.model_validate(
        make_rule(id="TEST-2025", admission_from=2025, admission_to=2025)
    )
    with pytest.raises(RuleSetError, match="중복"):
        check_rule_set([a, b])


def test_학과가_다르면_같은_입학년도도_가능():
    a = GraduationRule.model_validate(make_rule())
    b = GraduationRule.model_validate(make_rule(id="OTHER-2026", dept_code="8888"))
    check_rule_set([a, b])


def test_지원_범위_계산():
    rules = [
        GraduationRule.model_validate(make_rule(admission_from=2024, admission_to=2026)),
        GraduationRule.model_validate(make_rule(id="ARCH-2026", dept_code="7777", program_years=5)),
    ]
    scope = scope_from_rules(rules)
    assert scope.years_by_dept == {"9999": [2024, 2025, 2026], "7777": [2026]}
    assert scope.program_years("7777") == 5 and scope.program_years("9999") == 4
    assert scope.program_years("모름") == 4


def test_DB_행으로_지원_범위_계산():
    rows = [
        {
            "id": "A-2019",
            "dept_code": "3225",
            "admission_from": 2019,
            "admission_to": 2020,
            "program_years": 4,
        },
        {
            "id": "A-2021",
            "dept_code": "3225",
            "admission_from": 2021,
            "admission_to": 2021,
            "program_years": 4,
        },
    ]
    assert scope_from_rows(rows).years_by_dept == {"3225": [2019, 2020, 2021]}


def test_DB_행_변환():
    row = to_db_row(GraduationRule.model_validate(make_rule(verified_by="검수자")))
    assert row["id"] == "TEST-2026" and row["program_years"] == 4
    assert row["source_pages"] == [3, 4, 5]
    assert row["rule"]["buckets"][0]["min_credits"] == "24"
    json.dumps(row)  # jsonb로 보낼 수 있어야 한다


def test_저장소의_실제_규칙_파일은_모두_유효하다():
    rules = load_rule_files()  # data/rules/*.json
    assert rules, "data/rules에 규칙이 없다"
    for r in rules:
        assert r.handbook_id == "HANDBOOK-2026-1"
        assert all(b.sources for b in r.buckets)
