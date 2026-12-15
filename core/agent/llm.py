"""Gemini 답변 생성. JSON Schema로 받고 Pydantic으로 다시 검증한다.

키는 클라이언트를 만들 때만 꺼내며, 오류 메시지·로그에 넣지 않는다.
"""

from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, Field, SecretStr

PROMPT_VERSION = "advisor.v2"
PROMPT_PATH = Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md"
TIMEOUT_MS = 20_000  # 과부하 때 오래 기다리지 않고 다음 모델로 넘어간다


class Intent(StrEnum):
    RECOMMEND = "RECOMMEND"
    REGULATION = "REGULATION"
    PROGRESS = "PROGRESS"
    MIXED = "MIXED"  # 규정 + 추천·현황
    OTHER = "OTHER"


class LlmRecommendation(BaseModel):
    course_code: str
    reason: str


class LlmCitation(BaseModel):
    chunk_id: str
    quote: str


class LlmAnswer(BaseModel):
    intent: Intent
    answer: str = Field(min_length=1)
    recommendations: list[LlmRecommendation]
    citations: list[LlmCitation]


class LlmError(RuntimeError):
    """모델 호출 실패. `reason`은 화면·로그에 써도 되는 짧은 이유."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class AnswerModel(Protocol):
    def generate(self, model: str, system: str, prompt: str) -> LlmAnswer: ...


class GeminiAnswerModel:
    def __init__(self, client: Any):
        self.client = client

    def generate(self, model: str, system: str, prompt: str) -> LlmAnswer:
        from google.genai import errors, types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=LlmAnswer,
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
        )
        try:
            resp = self.client.models.generate_content(model=model, contents=prompt, config=config)
        except errors.APIError as e:
            raise LlmError("한도 초과" if e.code == 429 else f"API 오류 {e.code}") from None
        except Exception as e:  # 시간 초과·네트워크
            raise LlmError(type(e).__name__) from None
        try:
            return LlmAnswer.model_validate_json(resp.text or "")
        except ValueError:
            raise LlmError("형식 오류") from None


def create_answer_model(api_key: SecretStr) -> GeminiAnswerModel:
    """재시도는 SDK에 맡기지 않는다. 실패하면 바로 다음 모델로 넘어간다."""
    from google import genai
    from google.genai import types

    key = api_key.get_secret_value()
    if not key:
        raise ValueError("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
    options = types.HttpOptions(
        timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)
    )
    return GeminiAnswerModel(genai.Client(api_key=key, http_options=options))


def load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")
