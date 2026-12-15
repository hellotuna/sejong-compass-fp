import pytest

SETTINGS_ENV = (
    "SUPABASE_URL",
    "SUPABASE_SECRET_KEY",
    "PLANNING_DATA_TERM",
    "PLANNING_DISPLAY_TERM",
    "HANDBOOK_DISPLAY_LABEL",
    "MAX_QUESTIONS_PER_SESSION",
    "ACCESS_CODE",
    "GEMINI_API_KEY",
    "EMBEDDING_MODEL",
    "EMBEDDING_DIM",
    "LLM_MODEL",
    "LLM_FALLBACK_MODEL",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """실행 환경의 설정 환경변수가 단위 테스트에 섞이지 않게 지운다."""
    for name in SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def base_secrets() -> dict[str, object]:
    return {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_SECRET_KEY": "sb_secret_test-not-a-real-key",
        "PLANNING_DATA_TERM": "2026-1",
        "PLANNING_DISPLAY_TERM": "2027-1",
        "HANDBOOK_DISPLAY_LABEL": "2027-1학기 수강편람",
        "MAX_QUESTIONS_PER_SESSION": 30,
        "ACCESS_CODE": "",
    }
