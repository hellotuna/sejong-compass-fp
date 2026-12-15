import pytest
from pydantic import ValidationError

from core.config import load_settings


def test_secrets_값으로_설정을_만든다(clean_env, base_secrets):
    s = load_settings(base_secrets)
    assert s.PLANNING_DATA_TERM == "2026-1"
    assert s.PLANNING_DISPLAY_TERM == "2027-1"
    assert s.MAX_QUESTIONS_PER_SESSION == 30
    assert s.has_supabase
    assert not s.access_code_enabled


@pytest.mark.parametrize("term", ["2026-3", "26-1", "2026-1학기", "2026_1", "", "2026-s"])
def test_잘못된_학기_형식은_실패한다(clean_env, base_secrets, term):
    with pytest.raises(ValidationError):
        load_settings({**base_secrets, "PLANNING_DATA_TERM": term})
    with pytest.raises(ValidationError):
        load_settings({**base_secrets, "PLANNING_DISPLAY_TERM": term})


@pytest.mark.parametrize("term", ["2026-1", "2026-2", "2026-S", "2025-W"])
def test_허용되는_학기_형식(clean_env, base_secrets, term):
    assert term == load_settings({**base_secrets, "PLANNING_DATA_TERM": term}).PLANNING_DATA_TERM


def test_학기_설정이_없으면_실패한다(clean_env):
    with pytest.raises(ValidationError):
        load_settings({})


def test_환경변수가_secrets보다_우선한다(clean_env, base_secrets):
    clean_env.setenv("PLANNING_DISPLAY_TERM", "2027-2")
    assert load_settings(base_secrets).PLANNING_DISPLAY_TERM == "2027-2"


def test_키_값이_repr에_나오지_않는다(clean_env, base_secrets):
    s = load_settings(base_secrets)
    assert "sb_secret_test" not in repr(s)
    assert "sb_secret_test" not in str(s.model_dump())


def test_supabase_값이_없으면_has_supabase는_False(clean_env, base_secrets):
    s = load_settings({**base_secrets, "SUPABASE_SECRET_KEY": ""})
    assert not s.has_supabase


def test_gemini_키는_repr에_나오지_않고_기본_임베딩_설정이_있다(clean_env, base_secrets):
    s = load_settings({**base_secrets, "GEMINI_API_KEY": "gemini-test-not-a-real-key"})
    assert s.has_gemini
    assert "gemini-test" not in repr(s)
    assert (s.EMBEDDING_MODEL, s.EMBEDDING_DIM) == ("gemini-embedding-2", 1536)
    assert not load_settings(base_secrets).has_gemini


@pytest.mark.parametrize("dim", [64, 4096])
def test_임베딩_차원은_128에서_3072_사이(clean_env, base_secrets, dim):
    with pytest.raises(ValidationError):
        load_settings({**base_secrets, "EMBEDDING_DIM": dim})
