"""앱 설정.

값을 읽는 순서: 환경변수 → `load_settings(secrets)`로 넘긴 값(Streamlit 실행 시 `st.secrets`).
`core`는 streamlit을 import하지 않으므로 `app.py`가 `st.secrets.to_dict()`를 넘긴다.

학기 형식이 잘못되면 `pydantic.ValidationError`로 시작을 실패시킨다.
키 값은 `SecretStr`로 감싸 repr·에러 메시지에 노출되지 않게 한다.
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

LOCAL_SECRETS_PATH = Path(__file__).resolve().parents[1] / ".streamlit" / "secrets.toml"

TERM_PATTERN = r"^\d{4}-(1|2|S|W)$"

Term = Annotated[str, StringConstraints(pattern=TERM_PATTERN)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    SUPABASE_URL: str = ""
    SUPABASE_SECRET_KEY: SecretStr = SecretStr("")

    PLANNING_DATA_TERM: Term
    PLANNING_DISPLAY_TERM: Term
    HANDBOOK_DISPLAY_LABEL: str

    MAX_QUESTIONS_PER_SESSION: int = Field(default=30, ge=1)
    ACCESS_CODE: SecretStr = SecretStr("")

    # Gemini (D-1): 임베딩. 모델·차원을 바꾸면 수강편람·교과목 임베딩을 다시 만들어야 한다.
    GEMINI_API_KEY: SecretStr = SecretStr("")
    EMBEDDING_MODEL: str = "gemini-embedding-2"
    EMBEDDING_DIM: int = Field(default=1536, ge=128, le=3072)
    # 답변 생성: 한도 초과·오류면 FALLBACK, 그것도 안 되면 템플릿 답변 (decisions 2026-12-16)
    LLM_MODEL: str = "gemini-3.8-flash"
    LLM_FALLBACK_MODEL: str = "gemini-3.5-flash-lite"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 앞에 있을수록 우선. 환경변수가 secrets(init 값)보다 먼저.
        # .env 파일은 읽지 않는다(루트 .env는 다른 저장소에서 복사된 파일).
        return (env_settings, init_settings)

    @property
    def has_supabase(self) -> bool:
        return bool(self.SUPABASE_URL and self.SUPABASE_SECRET_KEY.get_secret_value())

    @property
    def has_gemini(self) -> bool:
        return bool(self.GEMINI_API_KEY.get_secret_value())

    @property
    def access_code_enabled(self) -> bool:
        return bool(self.ACCESS_CODE.get_secret_value())


def load_settings(secrets: Mapping[str, Any] | None = None) -> Settings:
    """환경변수와 (선택) secrets 매핑으로 Settings를 만든다."""
    return Settings(**dict(secrets or {}))


def load_local_settings(path: Path = LOCAL_SECRETS_PATH) -> Settings:
    """Streamlit 밖(스크립트·DB 테스트)용: 로컬 secrets.toml(있으면) + 환경변수."""
    secrets = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return load_settings(secrets)
