import math
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from core.embedding import (
    GeminiEmbedder,
    create_gemini_embedder,
    format_document,
    format_query,
    normalize,
    truncate,
    uses_task_prefix,
)


class FakeModels:
    """google-genai `client.models` 흉내: 요청을 기록하고 글 길이로 만든 벡터를 돌려준다."""

    def __init__(self, dim: int, drop: int = 0):
        self.dim = dim
        self.drop = drop
        self.calls: list[dict] = []

    def embed_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        texts = [c.parts[0].text for c in contents]
        embeddings = [
            SimpleNamespace(values=[float(len(t))] + [1.0] * (self.dim - 1))
            for t in texts[: len(texts) - self.drop]
        ]
        usage = SimpleNamespace(prompt_token_count=sum(len(t) for t in texts))
        return SimpleNamespace(embeddings=embeddings, usage_metadata=usage)


def make(model: str, dim: int = 4, batch_size: int = 2, drop: int = 0):
    models = FakeModels(dim, drop)
    return GeminiEmbedder(SimpleNamespace(models=models), model, dim, batch_size=batch_size), models


def test_모델별_입력_형식():
    assert uses_task_prefix("gemini-embedding-2")
    assert uses_task_prefix("models/gemini-embedding-2")
    assert not uses_task_prefix("gemini-embedding-001")
    assert format_query("gemini-embedding-2", "재수강 기준") == (
        "task: search result | query: 재수강 기준"
    )
    assert format_document("gemini-embedding-2", "본문", "5. 재수강 안내") == (
        "title: 5. 재수강 안내 | text: 본문"
    )
    assert format_document("gemini-embedding-2", "본문") == "title: none | text: 본문"
    assert format_query("gemini-embedding-001", "재수강 기준") == "재수강 기준"
    assert (
        format_document("gemini-embedding-001", "본문", "5. 재수강 안내") == "5. 재수강 안내\n본문"
    )


def test_embedding_2는_글머리를_쓰고_task_type을_보내지_않는다():
    embedder, models = make("gemini-embedding-2")
    embedder.embed_documents(["가", "나", "다"], titles=["제목", None, "제목"])
    embedder.embed_query("질문")
    # 글마다 Content 하나(문자열 목록은 하나로 합쳐지므로), 묶음 크기 2
    assert [len(c["contents"]) for c in models.calls] == [2, 1, 1]
    assert models.calls[0]["contents"][1].parts[0].text == "title: none | text: 나"
    assert models.calls[2]["contents"][0].parts[0].text == "task: search result | query: 질문"
    assert all(c["config"].task_type is None for c in models.calls)
    assert all(c["config"].output_dimensionality == 4 for c in models.calls)
    assert embedder.requests == 3


def test_embedding_001은_task_type을_쓴다():
    embedder, models = make("gemini-embedding-001")
    embedder.embed_documents(["가"], titles=["제목"])
    embedder.embed_query("질문")
    assert [c["config"].task_type for c in models.calls] == [
        "RETRIEVAL_DOCUMENT",
        "RETRIEVAL_QUERY",
    ]
    assert models.calls[0]["contents"][0].parts[0].text == "제목\n가"


def test_결과는_L2_정규화된다():
    embedder, _ = make("gemini-embedding-001")
    [vec] = embedder.embed_documents(["가나다"])
    assert math.isclose(sum(v * v for v in vec), 1.0)
    assert embedder.prompt_tokens == len("가나다")


def test_응답_개수가_다르면_실패한다():
    embedder, _ = make("gemini-embedding-2", drop=1)
    with pytest.raises(RuntimeError, match="맞지 않는다"):
        embedder.embed_documents(["가", "나"])


def test_제목_개수가_다르면_실패한다():
    embedder, _ = make("gemini-embedding-2")
    with pytest.raises(ValueError):
        embedder.embed_documents(["가", "나"], titles=["제목"])


def test_차원_줄이기와_정규화():
    assert truncate([3.0, 4.0, 12.0], 2) == pytest.approx([0.6, 0.8])
    with pytest.raises(ValueError):
        truncate([1.0], 2)
    with pytest.raises(ValueError):
        normalize([0.0, 0.0])


def test_키가_없으면_만들지_않는다():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        create_gemini_embedder(SecretStr(""), "gemini-embedding-2", 1536)
