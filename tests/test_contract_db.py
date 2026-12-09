"""Compass 기존 테이블 읽기 계약 테스트 (실제 DB).

실행: `uv run pytest -m db` — 환경변수 또는 `.streamlit/secrets.toml`의 값이 필요하다.
shared-contract.md §2의 테이블·컬럼이 모두 조회되는지 확인한다.
"""

import tomllib
from pathlib import Path

import pytest

from core.config import load_settings
from core.repo import COLUMNS, SHARED_READ_TABLES, Repo, create_repo

pytestmark = pytest.mark.db

SECRETS_PATH = Path(__file__).resolve().parents[1] / ".streamlit" / "secrets.toml"


@pytest.fixture(scope="module")
def settings():
    secrets = {}
    if SECRETS_PATH.exists():
        secrets = tomllib.loads(SECRETS_PATH.read_text(encoding="utf-8"))
    s = load_settings(secrets)
    if not s.has_supabase:
        pytest.skip("SUPABASE_URL / SUPABASE_SECRET_KEY 설정이 없다")
    return s


@pytest.fixture(scope="module")
def repo(settings) -> Repo:
    return create_repo(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY.get_secret_value())


@pytest.mark.parametrize("table", sorted(SHARED_READ_TABLES))
def test_계약_컬럼이_모두_조회된다(repo, table):
    # 존재하지 않는 컬럼이 있으면 PostgREST가 오류를 낸다.
    rows = repo.fetch_sample(table, limit=1)
    assert rows, f"{table}: 행이 없다"
    assert set(rows[0]) == set(COLUMNS[table])


def test_planning_학기_개설강좌가_있다(repo, settings):
    assert repo.count_offerings(settings.PLANNING_DATA_TERM) > 0


def test_학과_목록을_읽는다(repo):
    assert repo.list_departments()
