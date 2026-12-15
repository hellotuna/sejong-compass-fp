from unittest.mock import MagicMock

import pytest

from core.course_text import course_text
from core.rag import MAX_COURSE_K, search_courses
from core.repo import Repo, check_rpc, check_write
from scripts.load_course_embeddings import embed_and_store, load_eval, pending, report


def _row(code="000001", overview="개요", objectives="목표", name="데이터 통신"):
    return {"course_code": code, "name": name, "overview": overview, "objectives": objectives}


def test_입력_글은_개요와_목표를_합치고_같은_글은_한_번만():
    assert course_text(_row(overview=" 개 \n 요 ")).body == "개 요\n목표"
    assert course_text(_row(overview="같다", objectives="같다 ")).body == "같다"


def test_개요와_목표가_없으면_과목명만():
    t = course_text(_row(overview=None, objectives="  "))
    assert t.body == "데이터 통신" and t.name_only


def test_새_과목과_원문이_바뀐_과목만_다시_만든다():
    a, b, c = (course_text(_row(code=x)) for x in "abc")
    assert pending([a, b, c], {"a": a.source_hash, "b": "old"}) == [b, c]


class FakeEmbedder:
    model = "m"
    dim = 2

    def __init__(self):
        self.docs: list[tuple] = []
        self.queries: list[str] = []

    def embed_documents(self, texts, titles=None):
        self.docs.append((list(texts), list(titles)))
        return [[0.6, 0.8] for _ in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return [1.0, 0.0]


def test_묶음마다_저장한다():
    repo = MagicMock()
    repo.upsert_course_embeddings.side_effect = len
    texts = [course_text(_row(code=x)) for x in "abc"]
    embedder = FakeEmbedder()
    assert embed_and_store(repo, embedder, texts, batch_size=2) == 3
    batches = [c.args[0] for c in repo.upsert_course_embeddings.call_args_list]
    assert [len(b) for b in batches] == [2, 1]
    assert batches[0][0] == {
        "course_code": "a",
        "embed_model": "m",
        "source_hash": texts[0].source_hash,
        "embedding": [0.6, 0.8],
    }
    assert embedder.docs[0] == (["개요\n목표"] * 2, ["데이터 통신"] * 2)


def test_관심_분야_검색은_후보_안에서_유사도순():
    index = MagicMock()
    index.match_courses.return_value = [
        {"course_code": "b", "similarity": 0.4},
        {"course_code": "a", "similarity": 0.7},
    ]
    hits = search_courses(index, FakeEmbedder(), " 게임 ", k=2, restrict_to=["b", "a", "a"])
    assert [h.course_code for h in hits] == ["a", "b"]
    index.match_courses.assert_called_once_with(
        [1.0, 0.0], embed_model="m", k=2, restrict_to=["a", "b"]
    )


def test_후보가_빈_목록이면_호출_없이_빈_결과():
    index, embedder = MagicMock(), FakeEmbedder()
    assert search_courses(index, embedder, "게임", restrict_to=[]) == []
    index.match_courses.assert_not_called()
    assert embedder.queries == []


@pytest.mark.parametrize(("text", "k"), [(" ", 5), ("게임", 0), ("게임", MAX_COURSE_K + 1)])
def test_빈_관심_분야와_k_범위_밖은_거부(text, k):
    with pytest.raises(ValueError):
        search_courses(MagicMock(), FakeEmbedder(), text, k=k)


def test_repo_교과목_임베딩():
    check_write("fp_course_embeddings")
    check_rpc("fp_match_courses")
    client = MagicMock()
    q = client.table.return_value.select.return_value.eq.return_value.order.return_value
    pages = [[{"course_code": "a", "source_hash": "h"}], []]
    q.range.return_value.execute.side_effect = [MagicMock(data=p) for p in pages]
    repo = Repo(client)
    assert repo.course_embedding_hashes("m") == {"a": "h"}

    rows = [{"course_code": "a", "embed_model": "m"}]
    assert repo.upsert_course_embeddings(rows) == 1
    client.table.return_value.upsert.assert_called_once_with(
        rows, on_conflict="course_code,embed_model"
    )
    with pytest.raises(ValueError, match="secret"):
        repo.upsert_course_embeddings([{"secret": 1}])

    client.rpc.return_value.execute.return_value = MagicMock(data=[])
    assert repo.match_courses([0.1], embed_model="m", k=3, restrict_to=["a"]) == []
    client.rpc.assert_called_once_with(
        "fp_match_courses",
        {"query_embedding": [0.1], "match_count": 3, "model": "m", "restrict_codes": ["a"]},
    )


def test_평가_질문과_점검표():
    items = load_eval()
    assert len(items) >= 20 and len({i.id for i in items}) == len(items)
    texts = [course_text(_row(code="a", overview="", objectives=""))]
    text = report("2026-1", "m", texts, [(items[0], 2, ["a"]), (items[1], None, ["a"])])
    assert "Hit@3 1/2 (50%)" in text and "- a 데이터 통신" in text
