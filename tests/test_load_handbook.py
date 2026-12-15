import json

import pytest

from core.config import load_settings
from core.handbook import ChunkKind, HandbookChunk
from core.repo import COLUMNS
from scripts import load_handbook as lh

HID = "HANDBOOK-2026-1"


def _doc(**kw) -> dict:
    return {
        "id": HID,
        "term": "2026-1",
        "title": "2026-1학기 수강편람",
        "file_name": "handbook.pdf",
        "file_sha256": "0" * 64,
        "page_count": 10,
        **kw,
    }


def _chunk(cid: str, page: int = 1, hid: str = HID) -> HandbookChunk:
    return HandbookChunk(
        id=cid,
        handbook_id=hid,
        page_start=page,
        page_end=page,
        section_path="수강신청 > 학점 제한",
        kind=ChunkKind.TEXT,
        content="학기당 최대 신청학점은 …",
    )


def _write_build(directory, chunks) -> None:
    (directory / f"{HID}.document.json").write_text(
        json.dumps(_doc(), ensure_ascii=False), encoding="utf-8"
    )
    (directory / f"{HID}.chunks.jsonl").write_text(
        "".join(c.model_dump_json() + "\n" for c in chunks), encoding="utf-8"
    )


def test_chunk_rows는_DB_컬럼으로_바꾸고_반올림한다():
    rows = lh.chunk_rows([_chunk(f"{HID}:p1:c1")], [[0.123456789012, -0.5]], "m")
    assert rows == [
        {
            "id": f"{HID}:p1:c1",
            "handbook_id": HID,
            "page_start": 1,
            "page_end": 1,
            "section_path": "수강신청 > 학점 제한",
            "kind": "TEXT",
            "content": "학기당 최대 신청학점은 …",
            "embedding": [0.12345679, -0.5],
            "embed_model": "m",
        }
    ]
    assert set(rows[0]) <= set(COLUMNS["fp_handbook_chunks"])
    assert set(lh.HandbookDocument.model_validate(_doc()).model_dump()) <= set(
        COLUMNS["fp_handbook_documents"]
    )


def test_chunk_rows_개수가_다르면_예외():
    with pytest.raises(ValueError):
        lh.chunk_rows([_chunk("a")], [], "m")


def test_validate는_중복_다른_문서_쪽_범위를_잡는다():
    doc = lh.HandbookDocument.model_validate(_doc())
    chunks = [_chunk("a"), _chunk("a"), _chunk("b", hid="OTHER"), _chunk("c", page=11)]
    with pytest.raises(SystemExit) as e:
        lh.validate(doc, chunks, HID)
    assert all(word in str(e.value) for word in ("중복", "다른 문서", "쪽 범위"))


def _boom(*args, **kwargs):
    raise AssertionError("dry-run에서 외부 호출")


def test_dry_run은_임베딩_API와_DB를_부르지_않는다(
    tmp_path, capsys, monkeypatch, clean_env, base_secrets
):
    _write_build(tmp_path, [_chunk(f"{HID}:p1:c1"), _chunk(f"{HID}:p2:c1", page=2)])
    monkeypatch.setattr(lh, "load_local_settings", lambda: load_settings(base_secrets))
    monkeypatch.setattr(lh, "create_repo", _boom)
    monkeypatch.setattr(lh, "create_gemini_embedder", _boom)

    assert lh.main(["--dir", str(tmp_path), "--term", "2026-1"]) == 0
    out = capsys.readouterr().out
    assert "청크: 2개" in out and "dry-run" in out


def test_설정_차원이_DB와_다르면_API를_부르기_전에_멈춘다(
    tmp_path, monkeypatch, clean_env, base_secrets
):
    _write_build(tmp_path, [_chunk(f"{HID}:p1:c1")])
    settings = load_settings({**base_secrets, "EMBEDDING_DIM": 768})
    monkeypatch.setattr(lh, "load_local_settings", lambda: settings)
    monkeypatch.setattr(lh, "create_repo", _boom)
    monkeypatch.setattr(lh, "create_gemini_embedder", _boom)
    with pytest.raises(SystemExit, match="768"):
        lh.main(["--dir", str(tmp_path), "--term", "2026-1", "--apply"])


class FakeEmbedder:
    def __init__(self, model: str):
        self.model = model
        self.requests = 0

    def embed_documents(self, texts, titles=None):
        assert titles == ["수강신청 > 학점 제한"] * len(texts)
        self.requests += 1
        return [[0.6, 0.8] for _ in texts]


class FakeRepo:
    def __init__(self, stored: int):
        self.stored = stored
        self.calls: list[tuple] = []

    def upsert_handbook_document(self, row):
        self.calls.append(("document", row["id"]))

    def replace_handbook_chunks(self, handbook_id, rows):
        self.calls.append(("chunks", handbook_id, len(rows), rows[0]["embed_model"]))
        return len(rows), 1

    def count_handbook_chunks(self, handbook_id, embed_model):
        return self.stored


@pytest.fixture
def apply_env(tmp_path, monkeypatch, clean_env, base_secrets):
    _write_build(tmp_path, [_chunk(f"{HID}:p1:c1"), _chunk(f"{HID}:p2:c1", page=2)])
    settings = load_settings({**base_secrets, "GEMINI_API_KEY": "test-not-a-real-key"})
    monkeypatch.setattr(lh, "load_local_settings", lambda: settings)
    monkeypatch.setattr(lh, "create_gemini_embedder", lambda key, model, dim: FakeEmbedder(model))
    return tmp_path, settings


def test_apply는_임베딩을_모두_만든_뒤_문서와_청크를_적재한다(apply_env, monkeypatch, capsys):
    directory, settings = apply_env
    repo = FakeRepo(stored=2)
    monkeypatch.setattr(lh, "create_repo", lambda url, key: repo)

    assert lh.main(["--dir", str(directory), "--term", "2026-1", "--apply"]) == 0
    assert repo.calls == [("document", HID), ("chunks", HID, 2, settings.EMBEDDING_MODEL)]
    assert "옛 청크 1개 삭제, DB 2개" in capsys.readouterr().out


def test_apply_후_DB_청크_수가_다르면_실패(apply_env, monkeypatch):
    directory, _ = apply_env
    monkeypatch.setattr(lh, "create_repo", lambda url, key: FakeRepo(stored=1))
    with pytest.raises(SystemExit, match="DB 청크 수 1"):
        lh.main(["--dir", str(directory), "--term", "2026-1", "--apply"])
