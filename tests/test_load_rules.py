import json

from core.rules import GraduationRule
from scripts.load_rules import main, split_verified, summary
from tests.rule_factory import make_rule


def test_검수_안_된_규칙은_분리():
    a = GraduationRule.model_validate(make_rule(verified_by="검수자"))
    b = GraduationRule.model_validate(
        make_rule(id="TEST-2025", admission_from=2025, admission_to=2025)
    )
    ok, unverified = split_verified([a, b])
    assert [r.id for r in ok] == ["TEST-2026"] and [r.id for r in unverified] == ["TEST-2025"]
    assert "미검수" in summary([a, b])


def test_dry_run은_DB에_접속하지_않는다(tmp_path, capsys, monkeypatch):
    (tmp_path / "TEST-2026.json").write_text(
        json.dumps(make_rule(), ensure_ascii=False), encoding="utf-8"
    )

    def boom(*a, **k):
        raise AssertionError("dry-run에서 DB 접속")

    monkeypatch.setattr("scripts.load_rules.create_repo", boom)
    assert main(["--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "미검수 규칙은 적재하지 않습니다: TEST-2026" in out
