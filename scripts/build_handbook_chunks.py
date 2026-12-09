"""수강편람 PDF를 검색용 청크로 나눈다 (DB에 쓰지 않는다).

결과:
- data/build/handbook/<handbook_id>.chunks.jsonl   청크 (git 제외 — 편람 원문을 저장소에 다시 올리지 않는다)
- data/build/handbook/<handbook_id>.document.json  문서 메타 (파일 해시·쪽 수)
- docs/reports/handbook-chunks-<term>.md           장별 청크 수·길이 점검표

문서 ID·메타는 실제 원본 학기(PLANNING_DATA_TERM)로 기록한다. 화면 표기(HANDBOOK_DISPLAY_LABEL)와 다르다.

실행: uv run python -m scripts.build_handbook_chunks [--pdf PATH] [--term 2026-1]
"""

import argparse
import hashlib
import json
import re
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.utils import cluster_objects, extract_text

from core.config import load_local_settings
from core.handbook import (
    MAX_CHARS,
    MERGE_CHARS,
    MIN_CHARS,
    TABLE_RESERVE,
    Block,
    CellLine,
    ChunkKind,
    HandbookChunk,
    TableBlock,
    TableCell,
    TextLine,
    TocEntry,
    build_chunks,
    chapters_from_toc,
    handbook_id_for,
    parse_toc,
    split_list_rows,
)

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "data" / "build" / "handbook"
REPORT_DIR = ROOT / "docs" / "reports"
# 17장 외국인 유학생용 영어 강의 시간표는 개설강좌 DB와 겹치고 규정 문장이 없어 뺀다
SKIP_CHAPTERS = re.compile(r"International Students", re.IGNORECASE)
TOC_SEARCH_PAGES = 5
EPS = 1.0  # 셀 경계 비교 허용 오차(pt)
LINE_TOL = 3  # 같은 줄로 묶는 글자 높이 차(pt, pdfplumber 기본값과 같다)
SIDE_CHARS = 5  # 표 옆에 이만큼 글자가 걸치면 양옆이 트인 표로 본다


def find_pdf(raw_dir: Path = RAW_DIR) -> Path:
    found = sorted(raw_dir.glob("*수강편람*.pdf"))
    if len(found) != 1:
        raise SystemExit(
            f"{raw_dir}에 수강편람 PDF가 하나여야 한다 (찾은 수: {len(found)}). --pdf로 지정"
        )
    return found[0]


def _center_in(obj: dict[str, Any], bbox: Sequence[float]) -> bool:
    x0, top, x1, bottom = bbox
    cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
    return x0 <= cx < x1 and top <= cy < bottom


def cell_lines(chars: list[dict[str, Any]], bbox: Sequence[float]) -> list[CellLine]:
    """셀 안 글자를 줄로 묶는다(줄 높이·너비 비율 포함)."""
    width = max(bbox[2] - bbox[0], 1.0)
    lines = []
    for group in cluster_objects([c for c in chars if _center_in(c, bbox)], "top", LINE_TOL):
        text = extract_text(group).strip()
        if text:
            fill = (max(c["x1"] for c in group) - min(c["x0"] for c in group)) / width
            lines.append(CellLine(top=min(c["top"] for c in group), fill=fill, text=text))
    return lines


def to_table_block(table: Any, page_no: int) -> TableBlock | None:
    """pdfplumber 표 → TableBlock. 행·열은 셀 위쪽·왼쪽 좌표의 서로 다른 값, 병합 범위는 셀이 덮는 좌표 수."""
    bboxes = table.cells
    if not bboxes:
        return None
    tops = sorted({b[1] for b in bboxes})
    lefts = sorted({b[0] for b in bboxes})
    chars = [c for c in table.page.chars if c["text"].isprintable() and _center_in(c, table.bbox)]
    cells = []
    for bbox in bboxes:
        x0, top, x1, bottom = bbox
        lines = cell_lines(chars, bbox)
        cells.append(
            TableCell(
                row=tops.index(top),
                col=lefts.index(x0),
                text="\n".join(line.text for line in lines),
                rowspan=max(1, sum(1 for t in tops if top <= t < bottom - EPS)),
                colspan=max(1, sum(1 for x in lefts if x0 <= x < x1 - EPS)),
                lines=lines,
            )
        )
    block = TableBlock(
        page=page_no, top=table.bbox[1], n_rows=len(tops), n_cols=len(lefts), cells=cells
    )
    return split_list_rows(block)


def _side_chars(page: Any, tables: Sequence[Any]) -> int:
    """표 bbox 옆(같은 높이 구간, 표 밖)에 있는 글자 수 — 많으면 바깥 세로 테두리가 없는 표다."""
    n = 0
    for table in tables:
        x0, top, x1, bottom = table.bbox
        n += sum(
            1
            for c in page.chars
            if c["text"].strip()
            and c["top"] >= top + 2
            and c["bottom"] <= bottom - 2
            and (c["x1"] <= x0 or c["x0"] >= x1)
        )
    return n


def border_lines(page: Any) -> list[dict[str, Any]]:
    """가로선만 있고 양 끝 세로선이 없는 표(예: 학사일정)에 바깥 세로선을 보충한다.

    같은 범위(x0~x1)의 가로선이 3개 이상이면 한 표의 가로선으로 보고, 그 양 끝에 세로선이 없으면 만든다.
    """
    h = [e for e in page.edges if e["orientation"] == "h"]
    v = [e for e in page.edges if e["orientation"] == "v"]
    groups: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for e in h:
        groups.setdefault((round(e["x0"]), round(e["x1"])), []).append(e)
    out = []
    for edges in groups.values():
        if len(edges) < 3:
            continue
        top, bottom = min(e["top"] for e in edges), max(e["bottom"] for e in edges)
        for x in (min(e["x0"] for e in edges), max(e["x1"] for e in edges)):
            if not any(
                abs(e["x0"] - x) <= 2 and e["top"] < bottom and e["bottom"] > top for e in v
            ):
                out.append(
                    {
                        "object_type": "line",
                        "x0": x,
                        "x1": x,
                        "top": top,
                        "bottom": bottom,
                        "width": 0,
                        "height": bottom - top,
                    }
                )
    return out


def page_blocks(page: Any, page_no: int) -> list[Block]:
    """한 쪽의 표와 표 밖 본문 줄을 위에서 아래 순서로."""
    tables = page.find_tables()
    if _side_chars(page, tables) >= SIDE_CHARS and (extra := border_lines(page)):
        tables = page.find_tables({"explicit_vertical_lines": extra})
    blocks: list[Block] = []
    boxes = []
    for table in tables:
        block = to_table_block(table, page_no)
        if block is not None:
            blocks.append(block)
            boxes.append(table.bbox)

    def outside_tables(obj: dict[str, Any]) -> bool:
        if obj.get("object_type") != "char":
            return True
        # NUL 같은 제어 문자는 버린다(p113: 줄이 다른 제목이 앞 줄에 붙는 원인)
        return obj["text"].isprintable() and not any(_center_in(obj, b) for b in boxes)

    for line in page.filter(outside_tables).extract_text_lines(return_chars=False):
        blocks.append(TextLine(page=page_no, top=line["top"], text=line["text"]))
    blocks.sort(key=lambda b: b.top)
    return blocks


def read_toc(pdf: Any) -> tuple[int, list[TocEntry]]:
    """앞쪽에서 목차 줄이 가장 많은 쪽을 목차로 본다."""
    best: tuple[int, list[TocEntry]] = (0, [])
    for i, page in enumerate(pdf.pages[:TOC_SEARCH_PAGES], start=1):
        lines = [x["text"] for x in page.extract_text_lines(return_chars=False)]
        entries = parse_toc(lines)
        if len(entries) > len(best[1]):
            best = (i, entries)
    if not best[1]:
        raise SystemExit("목차를 찾지 못했다")
    return best


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def document_title(pdf_path: Path) -> str:
    """파일명에서 뒤쪽 날짜("_20260123")를 뺀 이름."""
    return re.sub(r"_\d{8}$", "", pdf_path.stem)


def _chapter_of(chunk: HandbookChunk) -> str:
    return chunk.section_path.split(" > ")[0]


def report(
    chunks: Sequence[HandbookChunk],
    toc: Sequence[TocEntry],
    doc: dict[str, Any],
    toc_page: int,
    skipped: Sequence[str],
) -> str:
    sizes = [len(c.content) for c in chunks]
    n_table = sum(c.kind is ChunkKind.TABLE for c in chunks)
    lines = [
        f"# 수강편람 청크 점검 — {doc['term']}",
        "",
        f"- 원본: `{doc['file_name']}` ({doc['page_count']}쪽, sha256 `{doc['file_sha256'][:12]}…`)",
        f"- 문서 ID: `{doc['id']}` (화면 표기는 `HANDBOOK_DISPLAY_LABEL`)",
        f"- 청크: {len(chunks)}개 (본문 {len(chunks) - n_table} / 표 {n_table}) · "
        f"길이 중앙값 {statistics.median(sizes):.0f}자 · 최대 {max(sizes)}자",
        f'- 기준: "1." 구역마다 {MAX_CHARS}자 안에서 묶고, {MIN_CHARS}자 미만은 같은 상위 구역'
        f"(장·로마 숫자 제목) 안의 이웃과 합침({MERGE_CHARS}자 이하). 표는 병합 셀을 채운 "
        f"마크다운 행으로, {MAX_CHARS - TABLE_RESERVE}자 안에서 고르게 나누고 머리행 반복",
        f"- 제외: 목차 앞쪽(표지·목차, 목차는 p{toc_page}), " + ", ".join(skipped),
        "- 이 파일은 점검용 요약이다. 청크 원문은 `data/build/handbook/`(git 제외)에 있다.",
        "",
        "## 장별",
        "",
        "| 장 | 쪽 | 청크 | 본문 | 표 | 평균 길이 | 최대 |",
        "|---|---|---|---|---|---|---|",
    ]
    for ch in chapters_from_toc(toc, doc["page_count"]):
        mine = [c for c in chunks if _chapter_of(c) == ch.title]
        if not mine:
            lines.append(f"| {ch.title} | {ch.start}~{ch.end} | 0 | | | | |")
            continue
        sz = [len(c.content) for c in mine]
        t = sum(c.kind is ChunkKind.TABLE for c in mine)
        lines.append(
            f"| {ch.title} | {ch.start}~{ch.end} | {len(mine)} | {len(mine) - t} | {t} | "
            f"{statistics.mean(sz):.0f} | {max(sz)} |"
        )

    over = [c for c in chunks if len(c.content) > MAX_CHARS]
    lines += ["", f"## {MAX_CHARS}자를 넘는 청크 ({len(over)}개)", ""]
    if over:
        lines += ["| id | 종류 | 길이 | 구역 |", "|---|---|---|---|"]
        lines += [f"| {c.id} | {c.kind} | {len(c.content)} | {c.section_path} |" for c in over]

    short = [c for c in chunks if len(c.content) < MIN_CHARS]
    lines += [
        "",
        f"## {MIN_CHARS}자 미만 청크 ({len(short)}개)",
        "",
        f"상위 구역 안에 합칠 이웃이 없거나, 합치면 {MERGE_CHARS}자를 넘는 것. "
        "구역 경로가 앞에 붙어 임베딩된다.",
        "",
    ]
    if short:
        lines += ["| id | 종류 | 길이 | 구역 |", "|---|---|---|---|"]
        lines += [f"| {c.id} | {c.kind} | {len(c.content)} | {c.section_path} |" for c in short]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pdf", type=Path, help="수강편람 PDF (기본: data/raw/*수강편람*.pdf)")
    parser.add_argument("--term", help="실제 원본 학기 (기본: PLANNING_DATA_TERM)")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    pdf_path = args.pdf or find_pdf()
    term = args.term or load_local_settings().PLANNING_DATA_TERM
    hid = handbook_id_for(term)

    with pdfplumber.open(pdf_path) as pdf:
        toc_page, toc = read_toc(pdf)
        blocks: list[Block] = []
        for i, page in enumerate(pdf.pages, start=1):
            blocks += page_blocks(page, i)
        page_count = len(pdf.pages)

    chunks = build_chunks(blocks, toc, hid, last_page=page_count, skip_chapters=SKIP_CHAPTERS)
    doc = {
        "id": hid,
        "term": term,
        "title": document_title(pdf_path),
        "file_name": pdf_path.name,
        "file_sha256": sha256_of(pdf_path),
        "page_count": page_count,
    }
    skipped = [
        f"{c.title} (p{c.start}~{c.end})"
        for c in chapters_from_toc(toc, page_count)
        if SKIP_CHAPTERS.search(c.title)
    ]

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{hid}.document.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (args.out / f"{hid}.chunks.jsonl").open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(c.model_dump_json() + "\n")
    report_path = REPORT_DIR / f"handbook-chunks-{term}.md"
    report_path.write_text(report(chunks, toc, doc, toc_page, skipped), encoding="utf-8")

    print(f"목차 p{toc_page}: 항목 {len(toc)}개 / 블록 {len(blocks)}개 → 청크 {len(chunks)}개")
    print(f"저장: {args.out / (hid + '.chunks.jsonl')}")
    print(f"점검표: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
