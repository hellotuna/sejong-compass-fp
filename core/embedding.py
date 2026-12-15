"""텍스트 임베딩 (Gemini). 수강편람 청크·교과목 개요와 질문을 같은 모델·차원의 벡터로 바꾼다.

모델별 입력 형식 (공식 문서 ai.google.dev/gemini-api/docs/embeddings, 2026-12-10 확인):
- gemini-embedding-2: task_type을 쓸 수 없고 글머리로 용도를 밝힌다.
  질문 "task: search result | query: {질문}", 문서 "title: {제목, 없으면 none} | text: {본문}".
  문자열 목록을 보내면 하나의 임베딩으로 합쳐지므로 글마다 Content로 감싸 보낸다.
- gemini-embedding-001: task_type(RETRIEVAL_QUERY / RETRIEVAL_DOCUMENT)을 쓴다. 제목 설정은 요청당 하나라
  묶음 요청에 쓸 수 없으므로 제목을 본문 첫 줄로 붙인다. 3072 미만 차원은 직접 정규화해야 한다.
결과는 모델과 상관없이 L2 정규화해 돌려준다(코사인 유사도 = 내적).

키는 호출 클라이언트를 만들 때만 꺼낸다. 오류 메시지·로그에 키를 넣지 않는다.
"""

import math
from collections.abc import Sequence
from typing import Any, Protocol

from pydantic import SecretStr

DEFAULT_BATCH = 20  # 요청 하나에 보내는 글 수(무료 등급 분당 토큰 한도를 넘지 않게 작게)
RETRY_STATUS = (429, 500, 502, 503, 504)
_PREFIX_MODELS = ("gemini-embedding-2",)


def uses_task_prefix(model: str) -> bool:
    """task_type 대신 글머리로 용도를 밝히는 모델인가."""
    return model.rsplit("/", 1)[-1].startswith(_PREFIX_MODELS)


def format_query(model: str, text: str) -> str:
    return f"task: search result | query: {text}" if uses_task_prefix(model) else text


def format_document(model: str, text: str, title: str | None = None) -> str:
    if uses_task_prefix(model):
        return f"title: {title or 'none'} | text: {text}"
    return f"{title}\n{text}" if title else text


def normalize(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        raise ValueError("영벡터는 정규화할 수 없다")
    return [v / norm for v in vec]


def truncate(vec: Sequence[float], dim: int) -> list[float]:
    """MRL 임베딩을 앞 dim개로 줄이고 다시 정규화한다."""
    if not 0 < dim <= len(vec):
        raise ValueError(f"차원 {dim}은 1~{len(vec)} 사이여야 한다")
    return normalize(vec[:dim])


class Embedder(Protocol):
    model: str
    dim: int

    def embed_documents(
        self, texts: Sequence[str], titles: Sequence[str | None] | None = None
    ) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class GeminiEmbedder:
    """`client`는 google-genai `Client`(테스트에서는 같은 모양의 가짜)."""

    def __init__(self, client: Any, model: str, dim: int, *, batch_size: int = DEFAULT_BATCH):
        if batch_size < 1:
            raise ValueError("batch_size는 1 이상")
        self.client = client
        self.model = model
        self.dim = dim
        self.batch_size = batch_size
        self.requests = 0  # 보낸 요청 수(비용·한도 점검용)
        self.prompt_tokens = 0  # 응답이 알려 준 입력 토큰 수(없으면 0)

    def embed_documents(
        self, texts: Sequence[str], titles: Sequence[str | None] | None = None
    ) -> list[list[float]]:
        heads = list(titles) if titles is not None else [None] * len(texts)
        if len(heads) != len(texts):
            raise ValueError("titles와 texts의 개수가 다르다")
        inputs = [format_document(self.model, t, h) for t, h in zip(texts, heads, strict=True)]
        return self.embed_inputs(inputs, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        return self.embed_inputs([format_query(self.model, text)], "RETRIEVAL_QUERY")[0]

    def embed_inputs(self, inputs: Sequence[str], task_type: str) -> list[list[float]]:
        """이미 형식을 맞춘 입력(format_query/format_document 결과)을 임베딩한다."""
        from google.genai import types

        task = None if uses_task_prefix(self.model) else task_type
        config = types.EmbedContentConfig(output_dimensionality=self.dim, task_type=task)
        out: list[list[float]] = []
        for start in range(0, len(inputs), self.batch_size):
            batch = inputs[start : start + self.batch_size]
            contents = [types.Content(parts=[types.Part(text=x)]) for x in batch]
            resp = self.client.models.embed_content(
                model=self.model, contents=contents, config=config
            )
            self.requests += 1
            usage = getattr(resp, "usage_metadata", None)
            self.prompt_tokens += getattr(usage, "prompt_token_count", None) or 0
            vectors = [e.values for e in (resp.embeddings or [])]
            if len(vectors) != len(batch) or any(not v or len(v) != self.dim for v in vectors):
                raise RuntimeError(
                    f"임베딩 응답이 요청과 맞지 않는다: 요청 {len(batch)}개·{self.dim}차원, "
                    f"응답 {len(vectors)}개"
                )
            out += [normalize(v) for v in vectors]
        return out


def create_gemini_embedder(
    api_key: SecretStr,
    model: str,
    dim: int,
    *,
    batch_size: int = DEFAULT_BATCH,
    attempts: int = 8,
) -> GeminiEmbedder:
    """한도 초과(429)·서버 오류는 SDK 재시도(지수 대기, 최대 60초)에 맡긴다."""
    from google import genai
    from google.genai import types

    key = api_key.get_secret_value()
    if not key:
        raise ValueError("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
    retry = types.HttpRetryOptions(
        attempts=attempts, initial_delay=2.0, max_delay=60.0, http_status_codes=list(RETRY_STATUS)
    )
    client = genai.Client(api_key=key, http_options=types.HttpOptions(retry_options=retry))
    return GeminiEmbedder(client, model, dim, batch_size=batch_size)
