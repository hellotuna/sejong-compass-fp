import pytest

from core.rag import MAX_TOP_K, search_handbook


class FakeEmbedder:
    model = "gemini-embedding-2"
    dim = 3

    def __init__(self):
        self.queries: list[str] = []

    def embed_documents(self, texts, titles=None):
        raise AssertionError("검색에서 문서 임베딩을 부르지 않는다")

    def embed_query(self, text):
        self.queries.append(text)
        return [1.0, 0.0, 0.0]


class FakeIndex:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list[dict] = []

    def match_handbook_chunks(self, embedding, *, handbook_id, embed_model, k):
        self.calls.append(
            {"embedding": embedding, "handbook_id": handbook_id, "embed_model": embed_model, "k": k}
        )
        return self.rows


def _row(cid: str, similarity: float) -> dict:
    return {
        "id": cid,
        "page_start": 12,
        "page_end": 13,
        "section_path": "수강신청 > 학점 제한",
        "kind": "TEXT",
        "content": "학기당 최대 신청학점은 …",
        "similarity": similarity,
    }


def test_질문을_임베딩해_같은_모델_청크를_점수순으로_돌려준다():
    index = FakeIndex([_row("H:p12:c1", 0.61), _row("H:p13:c2", 0.83)])
    embedder = FakeEmbedder()

    hits = search_handbook(index, embedder, "  최대 신청학점은?  ", handbook_id="H", k=2)

    assert embedder.queries == ["최대 신청학점은?"]
    assert index.calls == [
        {"embedding": [1.0, 0.0, 0.0], "handbook_id": "H", "embed_model": embedder.model, "k": 2}
    ]
    assert [h.id for h in hits] == ["H:p13:c2", "H:p12:c1"]
    assert hits[0].score == pytest.approx(0.83)
    assert hits[0].section_path == "수강신청 > 학점 제한"


def test_결과가_없으면_빈_목록():
    assert search_handbook(FakeIndex([]), FakeEmbedder(), "질문", handbook_id="H") == []


@pytest.mark.parametrize("query", ["", "   "])
def test_빈_질문은_거부(query):
    with pytest.raises(ValueError, match="비어"):
        search_handbook(FakeIndex([]), FakeEmbedder(), query, handbook_id="H")


@pytest.mark.parametrize("k", [0, MAX_TOP_K + 1])
def test_k_범위_밖은_거부(k):
    with pytest.raises(ValueError, match="k는"):
        search_handbook(FakeIndex([]), FakeEmbedder(), "질문", handbook_id="H", k=k)
