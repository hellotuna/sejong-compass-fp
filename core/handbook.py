"""수강편람 PDF → 검색용 청크 (순수 로직).

PDF 읽기(pdfplumber)는 `scripts/build_handbook_chunks.py`가 맡는다. 이 모듈은 쪽별 블록(본문 줄·표)을 받아
1. 목차로 장 범위를 정하고,
2. 제목 계층(로마 숫자 → "1." → "가." → "1)" → "가)")으로 구역 경로(`section_path`)를 만들고,
3. 표는 병합 셀을 채운 마크다운 행으로 바꾸고(긴 표는 머리행을 반복해 고르게 나눈다),
4. "1." 구역마다 본문 줄·표 조각을 청크로 묶는다. 묶음은 청크 수가 적고, 좋은 경계("가." 앞)에서 끊고,
   너무 짧은 청크가 없도록 고른다. 제목 줄만 남기고 끊지 않으므로 표 앞 제목·설명은 표와 같은 청크에 들어간다.
5. 짧은 청크(MIN_CHARS 미만)는 같은 상위 구역(장·로마 숫자 제목) 안의 이웃과 합친다(MERGE_CHARS 이하).
6. 그래도 남은 아주 짧은 청크(STUB_CHARS 미만, 제목만 남은 것 등)는 같은 상위 구역의 이웃에 붙인다
   (MAX_CHARS 이하). 장 첫머리 소개는 바로 뒤 상위 구역에 붙일 수 있다. 청크는 장을 넘지 않는다.

청크 ID는 `<handbook_id>:p<시작 쪽>:c<그 쪽에서 시작한 순번>` (docs/agent-spec.md T3).
표가 든 청크는 kind=TABLE, 나머지는 TEXT.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, Field

MIN_CHARS = 400  # 이보다 짧은 청크는 피한다(구역 자체가 짧으면 그대로 둔다)
MAX_CHARS = 1200  # 청크 최대 길이(한 줄·표 한 행이 이보다 길면 넘을 수 있다)
MERGE_CHARS = 800  # 짧은 청크를 이웃과 합칠 때 합친 길이의 상한
STUB_CHARS = 100  # 이보다 짧은 청크는 MAX_CHARS까지 이웃에 붙인다
TABLE_RESERVE = 150  # 표 조각을 이만큼 짧게 만들어 앞에 제목·설명이 붙을 자리를 남긴다
LINE_ALIGN_TOL = 2.0  # 셀 줄을 같은 높이로 보는 차이(pt)
WRAP_FILL = 0.85  # 셀 너비를 이만큼 채운 줄은 긴 글이 꺾인 것으로 본다


class ChunkKind(StrEnum):
    TEXT = "TEXT"
    TABLE = "TABLE"


class TextLine(BaseModel):
    """표 밖 본문 한 줄."""

    page: int = Field(ge=1)
    top: float = 0
    text: str


class CellLine(BaseModel):
    """셀 안 한 줄과 위치. 목록형 셀(학사일정의 날짜·행사처럼 줄마다 따로인 값)을 하위 행으로 나눌 때 쓴다."""

    top: float
    fill: float = Field(ge=0)  # 줄 너비 ÷ 셀 너비
    text: str


class TableCell(BaseModel):
    """표의 실제 셀. 병합 셀은 시작 위치(row, col)와 범위(rowspan, colspan)로 나타낸다."""

    row: int = Field(ge=0)
    col: int = Field(ge=0)
    text: str = ""
    rowspan: int = Field(default=1, ge=1)
    colspan: int = Field(default=1, ge=1)
    lines: list[CellLine] = Field(default_factory=list)  # 있으면 split_list_rows가 쓴다


class TableBlock(BaseModel):
    page: int = Field(ge=1)
    top: float = 0
    n_rows: int = Field(ge=1)
    n_cols: int = Field(ge=1)
    cells: list[TableCell]


Block = TextLine | TableBlock


class TocEntry(BaseModel):
    title: str
    page: int = Field(ge=1)
    sub: bool = False  # 목차의 "•" 항목(장 안의 하위 구역, 예: 입학년도별 교과과정)


class Chapter(BaseModel):
    title: str
    start: int
    end: int
    subs: list[TocEntry] = Field(default_factory=list)


class HandbookChunk(BaseModel):
    id: str
    handbook_id: str
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    section_path: str
    kind: ChunkKind
    content: str = Field(min_length=1)


def handbook_id_for(term: str) -> str:
    """실제 원본 학기로 문서 ID를 만든다(표기 학기가 아니다 — CLAUDE.md 학기 가정)."""
    return f"HANDBOOK-{term}"


# ---------------------------------------------------------------- 글 정리

_SPACES = re.compile(r"\s+")
_FOOTER = re.compile(r"^-\s*\d{1,4}\s*-$")  # 쪽 번호 "- 20 -"
_NON_WORD = re.compile(r"[\W_]")


def _clean(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def _norm(text: str) -> str:
    """제목 비교용: 글자·숫자만 남긴다(공백·문장부호·"❚" 같은 장식 기호 제거)."""
    return _NON_WORD.sub("", text)


# ---------------------------------------------------------------- 목차

_TOC_LINE = re.compile(r"^(?P<bullet>•\s*)?(?P<title>\S.*?)\s*(?:\.\s*){3,}(?P<page>\d{1,4})\s*$")


def parse_toc(lines: Iterable[str]) -> list[TocEntry]:
    """목차 줄("1. 수강신청 안내 . . . . 5", "• 2026학년도 입학자 교과과정 . . . 34")을 읽는다."""
    entries = []
    for raw in lines:
        m = _TOC_LINE.match(raw.strip())
        if m:
            entries.append(
                TocEntry(title=_clean(m["title"]), page=int(m["page"]), sub=bool(m["bullet"]))
            )
    return entries


def chapters_from_toc(entries: Sequence[TocEntry], last_page: int) -> list[Chapter]:
    """장 범위: 다음 장 시작 쪽 앞까지. 두 장이 한 쪽에서 시작하면 그 쪽을 함께 쓴다."""
    tops = [e for e in entries if not e.sub]
    chapters = []
    for i, e in enumerate(tops):
        nxt = tops[i + 1].page if i + 1 < len(tops) else last_page + 1
        end = max(e.page, nxt - 1)
        subs = [s for s in entries if s.sub and e.page <= s.page <= end]
        chapters.append(Chapter(title=e.title, start=e.page, end=end, subs=subs))
    return chapters


# ---------------------------------------------------------------- 제목 계층

_KO_SEQ = "가나다라마바사아자차카타파하"
_HEADINGS = (
    # "Ⅱ. [산학연계형] 스마트도시물관리" — 장 바로 아래 단계(목차 하위 구역과 같은 자리)
    (1, re.compile("^[\u2160-\u216b]{1,4}\\s*\\.\\s*\\S")),
    (2, re.compile(r"^\d{1,2}\.\s+\S")),  # "5. 폐강시점 및 기준" (날짜 "1.27."은 제외)
    (3, re.compile(rf"^[{_KO_SEQ}]\.\s*\S")),  # "가. 폐강시점"
    (4, re.compile(r"^\d{1,2}\)\s*\S")),  # "1) 1차 폐강"
    (5, re.compile(rf"^[{_KO_SEQ}]\)\s*\S")),  # "가) ..."
)
_DATE_LIKE = re.compile(r"^\d{1,2}\.\s*\d{1,2}\s*[(~\-]")  # "8. 17(월, 광복절 대체휴일)"
# 새 줄로 시작하는 표시(그 밖의 줄은 앞 줄에 이어 붙인다): ※ • · * ○ ◦ ▶ ▷ ► □ ■ ◇ ◆ ◎ √ - (1) ①~⑳ [
_LINE_START = re.compile(r"^(?:[※•·*○◦▶▷►□■◇◆◎√\-]|\(\d{1,2}\)|[①-⑳]|\[)")


def heading_level(text: str) -> int | None:
    if _DATE_LIKE.match(text):
        return None
    for level, pattern in _HEADINGS:
        if pattern.match(text):
            return level
    return None


def _label(text: str, limit: int = 30) -> str:
    """제목 줄에서 경로 이름만: "1. 개강일 : 2026년 3월 3일(화)" → "1. 개강일"."""
    head = re.split(r"\s*:\s", text, maxsplit=1)[0].strip()
    return head if len(head) <= limit else head[: limit - 1] + "…"


# ---------------------------------------------------------------- 표


def split_list_rows(block: TableBlock) -> TableBlock:
    """목록형 행을 줄마다 하위 행으로 나눈다.

    한 행에서 두 셀 이상이 같은 수(2 이상)의 줄을 같은 높이로 나란히 가지면(예: 학사일정의 "일자"·"학사일정"),
    i번째 줄끼리 짝이 되도록 하위 행을 만든다. 나머지 셀(월 등)은 하위 행 전체를 덮는다.
    셀 너비를 거의 채운 줄이 있으면 긴 글이 꺾인 것이므로 나누지 않는다.
    """
    by_row: dict[int, list[int]] = {}
    for i, c in enumerate(block.cells):
        by_row.setdefault(c.row, []).append(i)
    sub = [1] * block.n_rows
    split: set[int] = set()
    for r, ids in by_row.items():
        multi = [i for i in ids if block.cells[i].rowspan == 1 and len(block.cells[i].lines) >= 2]
        if len(multi) < 2:
            continue
        lines = [block.cells[i].lines for i in multi]
        k = len(lines[0])
        if any(len(ls) != k for ls in lines):
            continue
        tops = [[ls[j].top for ls in lines] for j in range(k)]
        if any(max(t) - min(t) > LINE_ALIGN_TOL for t in tops):
            continue
        if any(line.fill >= WRAP_FILL for ls in lines for line in ls[:-1]):
            continue
        sub[r] = k
        split.update(multi)
    if not split:
        return block

    start, acc = [], 0
    for s in sub:
        start.append(acc)
        acc += s
    cells = []
    for i, c in enumerate(block.cells):
        if i in split:
            cells += [
                TableCell(row=start[c.row] + j, col=c.col, colspan=c.colspan, text=line.text)
                for j, line in enumerate(c.lines)
            ]
        else:
            last = min(c.row + c.rowspan, block.n_rows) - 1
            span = start[last] + sub[last] - start[c.row]
            cells.append(c.model_copy(update={"row": start[c.row], "rowspan": span}))
    return block.model_copy(update={"n_rows": acc, "cells": cells})


def table_grid(block: TableBlock) -> list[list[int | None]]:
    """각 위치를 덮는 셀의 번호(block.cells 기준). 병합 셀은 덮는 모든 위치에 같은 번호."""
    grid: list[list[int | None]] = [[None] * block.n_cols for _ in range(block.n_rows)]
    for i, c in enumerate(block.cells):
        for r in range(c.row, min(c.row + c.rowspan, block.n_rows)):
            for k in range(c.col, min(c.col + c.colspan, block.n_cols)):
                if grid[r][k] is None:
                    grid[r][k] = i
    return grid


def _full_width(ids: Sequence[int | None]) -> int | None:
    """한 셀이 행 전체를 덮으면 그 셀 번호."""
    first = ids[0]
    return first if first is not None and all(i == first for i in ids) else None


def _md(text: str) -> str:
    return _clean(text).replace("|", "\\|")


def _header_rows(block: TableBlock, grid: list[list[int | None]], rows: list[int]) -> int:
    """머리행 수: 첫 행에 여러 열을 묶는 제목이 있고 나머지 열 제목이 아래 행까지 내려오면,
    그 열 제목이 덮는 행 수만큼(예: 교양필수 → 학문 → 기초, 3줄)을 머리로 본다."""
    if len(rows) < 3:
        return 1
    first = [block.cells[i] for i in dict.fromkeys(grid[rows[0]]) if i is not None]
    if not any(c.colspan > 1 for c in first):
        return 1
    if not all(c.colspan > 1 or c.rowspan >= 2 for c in first):
        return 1
    depth = max((c.rowspan for c in first if c.colspan == 1), default=2)
    return max(2, min(depth, len(rows) - 1))


def is_layout_box(block: TableBlock) -> bool:
    """1행 또는 1열짜리 '표'는 테두리 상자이므로 본문으로 다룬다."""
    return block.n_rows < 2 or block.n_cols < 2


def table_lines(block: TableBlock) -> list[TextLine]:
    """상자 안 글을 본문 줄로."""
    lines = []
    for c in sorted(block.cells, key=lambda c: (c.row, c.col)):
        for part in c.text.splitlines():
            if part.strip():
                lines.append(TextLine(page=block.page, top=block.top, text=part))
    return lines


def _split_rows(rows: list[str], room: int) -> list[list[str]]:
    """행들을 `room`자 안에서 나누되, 조각 수는 그대로 두고 길이를 고르게 맞춘다."""
    greedy: list[list[str]] = [[]]
    size = 0
    for row in rows:
        add = len(row) + 1
        if greedy[-1] and size + add > room:
            greedy.append([])
            size = 0
        greedy[-1].append(row)
        size += add
    if len(greedy) == 1:
        return greedy
    target = sum(len(r) + 1 for r in rows) / len(greedy)
    pieces: list[list[str]] = [[]]
    size = 0
    for row in rows:
        add = len(row) + 1
        full = size + add > room or (size >= target and len(pieces) < len(greedy))
        if pieces[-1] and full:
            pieces.append([])
            size = 0
        pieces[-1].append(row)
        size += add
    return pieces if len(pieces) <= len(greedy) else greedy


def render_table(block: TableBlock, max_chars: int = MAX_CHARS) -> list[str]:
    """표 → 마크다운 조각들. 세로 병합은 아래 행에, 가로 병합은 옆 열에 같은 값을 채운다.

    표 위의 제목 행(한 셀이 행 전체를 덮음)과 머리행은 조각마다 반복한다.
    """
    grid = table_grid(block)
    texts = [_md(c.text) for c in block.cells]
    rows = list(range(block.n_rows))
    captions = []
    while rows and (i := _full_width(grid[rows[0]])) is not None:
        if texts[i]:
            captions.append(texts[i])
        rows.pop(0)
    if not rows:
        return ["\n".join(captions)] if captions else []

    n_head = _header_rows(block, grid, rows)
    labels = []
    for k in range(block.n_cols):
        parts: list[str] = []
        for r in rows[:n_head]:
            i = grid[r][k]
            if i is not None and texts[i] and texts[i] not in parts:
                parts.append(texts[i])
        labels.append(" > ".join(parts))
    head = ["| " + " | ".join(labels) + " |", "|" + "---|" * block.n_cols]

    body = []
    for r in rows[n_head:]:
        ids = grid[r]
        full = _full_width(ids)
        if full is not None:
            values = [texts[full]] + [""] * (block.n_cols - 1)
        else:
            values = [texts[i] if i is not None else "" for i in ids]
        if any(values):
            body.append("| " + " | ".join(values) + " |")

    prefix = "\n".join(captions + head)
    if not body:
        return [prefix]
    return [prefix + "\n" + "\n".join(p) for p in _split_rows(body, max_chars - len(prefix) - 1)]


# ---------------------------------------------------------------- 걷기 (장·구역 추적)

_PATH_LEN = 6  # 0 장, 1 하위 구역(목차 • 또는 로마 숫자 제목), 2 "1.", 3 "가.", 4 "1)", 5 "가)"
_KEY_LEN = 4  # 청크 구역 경로는 "가." 단계까지
_SECTION_LEN = 3  # 1차로 나누는 구역: 장·하위 구역(로마 숫자)·"1."
_SCOPE_LEN = 2  # 짧은 청크를 합칠 수 있는 범위: 장·하위 구역(로마 숫자)


def _title_match(line_norm: str, title_norm: str) -> bool:
    """제목과 같거나, 두 줄로 꺾인 긴 제목의 한 줄(제목의 절반 이상)이면 제목 줄로 본다."""
    if not line_norm or not title_norm:
        return False
    if line_norm == title_norm:
        return True
    return len(line_norm) >= max(4, len(title_norm) // 2) and line_norm in title_norm


@dataclass
class _Walker:
    chapters: list[Chapter]
    skip: re.Pattern[str] | None
    current: Chapter | None = None
    active: bool = False
    page: int = 0
    toc_sub: str = ""  # 지금 쪽의 목차 하위 구역(로마 숫자 제목과 같은 자리를 쓰므로 따로 기억한다)
    path: list[str] = field(default_factory=lambda: [""] * _PATH_LEN)

    def _switch(self, chapter: Chapter | None) -> None:
        self.current = chapter
        self.active = chapter is not None and not (self.skip and self.skip.search(chapter.title))
        self.toc_sub = ""
        self.path = [chapter.title if chapter else ""] + [""] * (_PATH_LEN - 1)

    def enter_page(self, page: int) -> None:
        if page == self.page:
            return
        self.page = page
        if self.current is None or not self.current.start <= page <= self.current.end:
            self._switch(next((c for c in self.chapters if c.start <= page <= c.end), None))
        self._enter_sub()

    def _clear_from(self, level: int) -> None:
        for k in range(level, _PATH_LEN):
            self.path[k] = ""

    def take_title(self, text: str) -> bool:
        """장·하위 구역 제목 줄이면 True(본문에서 뺀다). 같은 쪽에서 새 장이 시작하면 장을 바꾼다."""
        n = _norm(text)
        for c in self.chapters:
            if c.start == self.page and _title_match(n, _norm(c.title)):
                if c is not self.current:
                    self._switch(c)
                    self._enter_sub()
                return True
        if self.current is not None:
            return any(
                s.page == self.page and _title_match(n, _norm(s.title)) for s in self.current.subs
            )
        return False

    def _enter_sub(self) -> None:
        """목차 하위 구역이 바뀌는 쪽이면 경로를 그 구역으로 바꾼다."""
        if self.current is None:
            return
        sub = ""
        for s in self.current.subs:
            if s.page <= self.page:
                sub = s.title
        if sub != self.toc_sub:
            self.toc_sub = sub
            self.set_heading(1, sub)

    def set_heading(self, level: int, label: str) -> None:
        self.path[level] = label
        self._clear_from(level + 1)

    def key(self) -> tuple[str, ...]:
        return tuple(self.path[:_KEY_LEN])


# ---------------------------------------------------------------- 조각 → 청크

_HEADING_ONLY = 60  # 이 길이 이하인 제목 줄 바로 뒤에서는 끊지 않는다
_GROUP_COST = 100  # 청크 하나의 비용(청크 수를 줄인다)
_SHORT_COST = 60  # MIN_CHARS보다 짧은 청크의 최대 벌점


@dataclass
class _Seg:
    """청크를 이루는 조각: 본문 한 항목(이어진 줄을 합친 것) 또는 표 조각 하나."""

    key: tuple[str, ...]
    kind: ChunkKind
    page_start: int
    page_end: int
    text: str
    level: int | None = None
    cut: bool = False  # 긴 줄을 자른 뒷부분


def _break_cost(prev: _Seg, cur: _Seg) -> int:
    """cur 앞에서 청크를 끊는 비용. 낮을수록 좋은 경계."""
    if prev.kind is ChunkKind.TEXT and prev.level is not None and len(prev.text) <= _HEADING_ONLY:
        return 200  # 제목 줄만 앞 청크 끝에 남기지 않는다
    if cur.kind is ChunkKind.TABLE:
        return 5 if prev.kind is ChunkKind.TABLE else 10
    if cur.cut:
        return 40
    if cur.level is not None and cur.level <= 3:
        return 0
    if cur.level == 4:
        return 5
    if prev.kind is ChunkKind.TABLE:
        return 15  # 표 아래 설명은 표와 함께 두는 편이 낫다
    return 15 if cur.level == 5 or _LINE_START.match(cur.text) else 40


def _partition(segs: Sequence[_Seg], min_chars: int, max_chars: int) -> list[list[_Seg]]:
    """한 구역의 조각들을 이어진 묶음으로 나눈다(동적 계획법: 청크 수·경계 비용·짧은 청크 벌점의 합 최소).

    묶음은 max_chars를 넘지 않는다. 조각 하나가 그보다 길면 그 조각만으로 묶음이 된다.
    """
    n = len(segs)
    best = [0.0] + [float("inf")] * n
    back = [0] * (n + 1)
    for i in range(1, n + 1):
        size = -1
        for j in range(i - 1, -1, -1):
            size += len(segs[j].text) + 1
            if size > max_chars and i - j > 1:
                break
            cost = best[j] + _GROUP_COST + (_break_cost(segs[j - 1], segs[j]) if j else 0)
            if size < min_chars:
                cost += _SHORT_COST * ((min_chars - size) / min_chars) ** 2
            if cost < best[i]:
                best[i], back[i] = cost, j
    groups = []
    i = n
    while i > 0:
        groups.append(list(segs[back[i] : i]))
        i = back[i]
    return groups[::-1]


def _split_long(seg: _Seg, max_chars: int) -> list[_Seg]:
    """본문 한 항목이 너무 길면 문장 끝("다. ")이나 공백에서 자른다."""
    if seg.kind is ChunkKind.TABLE or len(seg.text) <= max_chars:
        return [seg]
    out = []
    text = seg.text
    while len(text) > max_chars:
        cut = text.rfind("다. ", 0, max_chars)
        cut = cut + 2 if cut > max_chars // 2 else text.rfind(" ", 0, max_chars)
        if cut <= 0:
            cut = max_chars
        out.append(_Seg(seg.key, seg.kind, seg.page_start, seg.page_end, text[:cut].strip()))
        text = text[cut:].strip()
    if text:
        out.append(_Seg(seg.key, seg.kind, seg.page_start, seg.page_end, text))
    out[0].level = seg.level
    for part in out[1:]:
        part.cut = True
    return out


def _segments(blocks: Iterable[Block], walker: _Walker, max_chars: int) -> list[_Seg]:
    segs: list[_Seg] = []
    table_room = max(max_chars - TABLE_RESERVE, max_chars // 2)
    for block in blocks:
        walker.enter_page(block.page)
        if isinstance(block, TableBlock) and not is_layout_box(block):
            if walker.active:
                key = walker.key()
                for piece in render_table(block, table_room):
                    segs.append(_Seg(key, ChunkKind.TABLE, block.page, block.page, piece))
            continue
        lines = [block] if isinstance(block, TextLine) else table_lines(block)
        for line in lines:
            text = _clean(line.text)
            if not text or _FOOTER.match(text) or walker.take_title(text) or not walker.active:
                continue
            level = heading_level(text)
            if level is not None:
                walker.set_heading(level, _label(text))
            key = walker.key()
            last = segs[-1] if segs else None
            if (
                last is not None
                and last.kind is ChunkKind.TEXT
                and last.key == key
                and level is None
                and not _LINE_START.match(text)
            ):
                last.text = f"{last.text} {text}"
                last.page_end = line.page
            else:
                segs.append(_Seg(key, ChunkKind.TEXT, line.page, line.page, text, level))
    return [part for seg in segs for part in _split_long(seg, max_chars)]


def _sections(segs: Sequence[_Seg]) -> list[list[_Seg]]:
    out: list[list[_Seg]] = []
    for seg in segs:
        if out and out[-1][-1].key[:_SECTION_LEN] == seg.key[:_SECTION_LEN]:
            out[-1].append(seg)
        else:
            out.append([seg])
    return out


def _size(group: Sequence[_Seg]) -> int:
    return sum(len(s.text) for s in group) + len(group) - 1


def _fits(a: Sequence[_Seg], b: Sequence[_Seg], limit: int) -> bool:
    return _size(a) + 1 + _size(b) <= limit


def _merge_small(groups: Sequence[list[_Seg]], min_chars: int, limit: int) -> list[list[_Seg]]:
    """짧은 묶음을 같은 상위 구역(장·로마 숫자 제목) 안의 앞 묶음과 합친다(합친 길이 ≤ limit)."""
    out: list[list[_Seg]] = []
    for group in groups:
        if out:
            prev = out[-1]
            if (
                prev[0].key[:_SCOPE_LEN] == group[0].key[:_SCOPE_LEN]
                and min(_size(prev), _size(group)) < min_chars
                and _fits(prev, group, limit)
            ):
                prev.extend(group)
                continue
        out.append(list(group))
    return out


def _absorb_stubs(
    groups: Sequence[list[_Seg]], stub_chars: int, max_chars: int
) -> list[list[_Seg]]:
    """아주 짧은 묶음을 뒤(없으면 앞) 묶음에 붙인다. 같은 상위 구역 안에서만 붙이되,
    장 첫머리 소개(로마 숫자 제목 앞)는 같은 장의 바로 뒤 상위 구역에 붙일 수 있다."""
    out = [list(g) for g in groups]
    i = 0
    while i < len(out):
        group = out[i]
        if _size(group) < stub_chars:
            scope = group[0].key[:_SCOPE_LEN]
            nxt = out[i + 1] if i + 1 < len(out) else None
            prev = out[i - 1] if i > 0 else None
            if (
                nxt is not None
                and _fits(group, nxt, max_chars)
                and (
                    nxt[0].key[:_SCOPE_LEN] == scope
                    or (scope[1] == "" and nxt[0].key[0] == scope[0])
                )
            ):
                nxt[:0] = group
                del out[i]
                continue
            if (
                prev is not None
                and _fits(prev, group, max_chars)
                and prev[-1].key[:_SCOPE_LEN] == scope
            ):
                prev.extend(group)
                del out[i]
                continue
        i += 1
    return out


def _path(keys: Sequence[tuple[str, ...]]) -> str:
    """묶인 조각들의 공통 경로."""
    common = list(keys[0])
    for key in keys[1:]:
        for k in range(len(common)):
            if common[k] != key[k]:
                common = common[:k]
                break
    return " > ".join(p for p in common if p)


def build_chunks(
    blocks: Iterable[Block],
    toc: Sequence[TocEntry],
    handbook_id: str,
    *,
    last_page: int,
    skip_chapters: re.Pattern[str] | None = None,
    min_chars: int = MIN_CHARS,
    max_chars: int = MAX_CHARS,
    merge_chars: int = MERGE_CHARS,
) -> list[HandbookChunk]:
    """쪽·위치 순으로 정렬된 블록 → 청크. 목차 첫 장 앞(표지·목차)과 `skip_chapters`에 맞는 장은 뺀다."""
    walker = _Walker(chapters_from_toc(toc, last_page), skip_chapters)
    groups = [
        group
        for section in _sections(_segments(blocks, walker, max_chars))
        for group in _partition(section, min_chars, max_chars)
    ]
    groups = _merge_small(groups, min_chars, min(merge_chars, max_chars))
    groups = _absorb_stubs(groups, min(STUB_CHARS, min_chars), max_chars)
    chunks = []
    per_page: dict[int, int] = {}
    for group in groups:
        start = min(s.page_start for s in group)
        per_page[start] = per_page.get(start, 0) + 1
        has_table = any(s.kind is ChunkKind.TABLE for s in group)
        chunks.append(
            HandbookChunk(
                id=f"{handbook_id}:p{start}:c{per_page[start]}",
                handbook_id=handbook_id,
                page_start=start,
                page_end=max(s.page_end for s in group),
                section_path=_path([s.key for s in group]),
                kind=ChunkKind.TABLE if has_table else ChunkKind.TEXT,
                content="\n".join(s.text for s in group),
            )
        )
    return chunks


def embedding_text(chunk: HandbookChunk) -> str:
    """임베딩 입력: 구역 경로를 앞에 붙여 짧은 청크도 문맥을 갖게 한다."""
    return f"{chunk.section_path}\n{chunk.content}" if chunk.section_path else chunk.content
