import pytest

from core.handbook import ChunkKind, HandbookChunk
from scripts.compare_embeddings import (
    BM25,
    EvalItem,
    bigrams,
    first_hit,
    is_gold,
    load_eval,
    metrics,
    rrf,
)


def _chunk(page_start: int, page_end: int, content: str) -> HandbookChunk:
    return HandbookChunk(
        id=f"H:p{page_start}:c1",
        handbook_id="H",
        page_start=page_start,
        page_end=page_end,
        section_path="장",
        kind=ChunkKind.TEXT,
        content=content,
    )


def test_평가_질문_파일은_형식이_맞고_id가_유일하다():
    items = load_eval()
    assert len(items) >= 30
    assert len({it.id for it in items}) == len(items)


def test_정답_청크는_쪽이_겹치고_근거_문구를_모두_담는다():
    item = EvalItem(id="q", question="?", gold_pages=[12], must_contain=["최대 18학점", "재학생"])
    assert is_gold(item, _chunk(11, 12, "재학생은  학기당\n최대 18학점까지"))
    assert not is_gold(item, _chunk(13, 13, "재학생은 최대 18학점"))  # 쪽이 다르다
    assert not is_gold(item, _chunk(12, 12, "최대 18학점"))  # 문구 하나가 없다


def test_글자_2gram():
    assert bigrams("수강신청 A, 학점") == ["수강", "강신", "신청", "a", "학점"]


def test_BM25는_겹치는_2gram이_많은_문서를_위로():
    docs = [bigrams("졸업 학점 안내"), bigrams("재수강 신청 기간"), bigrams("수강신청 학점 제한")]
    scores = BM25(docs).scores(bigrams("수강신청 학점"))
    assert scores.argmax() == 2


def test_RRF는_두_순위에_모두_있는_항목을_위로():
    assert rrf([1, 2, 3], [3, 4, 1])[:2] == [1, 3]


def test_지표():
    ranks = [[5, 1, 2], [7, 8, 9], [3, 4, 0]]
    golds = [{1}, {0}, {3}]
    hits = [first_hit(r, g) for r, g in zip(ranks, golds, strict=True)]
    assert hits == [2, None, 1]
    m = metrics(hits)
    assert m["Hit@1"] == pytest.approx(1 / 3)
    assert m["Hit@3"] == pytest.approx(2 / 3)
    assert m["MRR@10"] == pytest.approx((1 / 2 + 1) / 3)
