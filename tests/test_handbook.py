import re

import pytest

from core.handbook import (
    CellLine,
    ChunkKind,
    TableBlock,
    TableCell,
    TextLine,
    TocEntry,
    build_chunks,
    chapters_from_toc,
    embedding_text,
    handbook_id_for,
    heading_level,
    is_layout_box,
    parse_toc,
    render_table,
    split_list_rows,
    table_lines,
)

HID = "HANDBOOK-2026-1"


def L(page: int, text: str) -> TextLine:
    return TextLine(page=page, text=text)


def T(
    rows: list[list[str | None]],
    spans: dict[tuple[int, int], tuple[int, int]] | None = None,
    page: int = 7,
) -> TableBlock:
    """None은 다른 셀에 덮인 위치. spans[(행, 열)] = (rowspan, colspan)."""
    spans = spans or {}
    cells = [
        TableCell(
            row=r,
            col=c,
            text=v,
            rowspan=spans.get((r, c), (1, 1))[0],
            colspan=spans.get((r, c), (1, 1))[1],
        )
        for r, row in enumerate(rows)
        for c, v in enumerate(row)
        if v is not None
    ]
    return TableBlock(page=page, n_rows=len(rows), n_cols=len(rows[0]), cells=cells)


def test_문서_ID는_실제_원본_학기로_만든다():
    assert handbook_id_for("2026-1") == "HANDBOOK-2026-1"


def test_목차_읽기():
    lines = [
        "< 차 례 >",
        "2026학년도 학사일정 . . . . . . . 3",
        "1. 수강신청 안내 . . . . . . . . . 5",
        "수강신청 일정, 관심과목담기, 수강신청 절차 및 유의사항,",
        "7. 입학년도별 교과과정 안내 . . . . . . 34",
        "• 2026학년도 입학자 교과과정 . . . . . 34",
        "• 2025학년도 입학자 교과과정 . . . . . 38",
        "8. 자유전공학부 교육과정 안내 . . . . 71",
    ]
    assert [(e.title, e.page, e.sub) for e in parse_toc(lines)] == [
        ("2026학년도 학사일정", 3, False),
        ("1. 수강신청 안내", 5, False),
        ("7. 입학년도별 교과과정 안내", 34, False),
        ("2026학년도 입학자 교과과정", 34, True),
        ("2025학년도 입학자 교과과정", 38, True),
        ("8. 자유전공학부 교육과정 안내", 71, False),
    ]


def test_장_범위와_같은_쪽에서_시작하는_장():
    toc = [
        TocEntry(title="4. 교과과정 이수 안내", page=28),
        TocEntry(title="5. 재수강 안내", page=33),
        TocEntry(title="6. 동일 교양 과목 안내", page=33),
        TocEntry(title="7. 입학년도별 교과과정 안내", page=34),
        TocEntry(title="2026학년도 입학자 교과과정", page=34, sub=True),
    ]
    chapters = chapters_from_toc(toc, last_page=40)
    assert [(c.start, c.end) for c in chapters] == [(28, 32), (33, 33), (33, 33), (34, 40)]
    assert [s.title for s in chapters[3].subs] == ["2026학년도 입학자 교과과정"]


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("\u2161. [산학연계형] 스마트도시물관리", 1),
        ("\u2169\u2166. [자율지능IoT융합전공]", 1),
        ("5. 폐강시점 및 기준", 2),
        ("가. 폐강시점", 3),
        ("1) 1차 폐강 : 수강신청 기간 종료 후", 4),
        ("가) 1학기 발생한 유휴 학점", 5),
        ("1.27.(화) 10:00 - 1.30.(금) 16:00", None),
        ("2026. 1. 23.(금) 기준으로 출력된 자료", None),
        ("8. 17(월, 광복절 대체휴일), 9. 24~26(목~토, 추석)", None),
        ("12. 25(금, 성탄절)", None),
        ("본 편람의 안내와 강의시간표를", None),
    ],
)
def test_제목_계층(text, level):
    assert heading_level(text) == level


def test_표_세로_병합은_아래_행에_채운다():
    block = T(
        [
            ["이수구분", "폐강 기준", "비고"],
            ["전공선택", "10명 미만", "입학정원 30명 미만"],
            [None, "15명 미만", "입학정원 30-60명 미만"],
        ],
        spans={(1, 0): (2, 1)},
    )
    assert render_table(block) == [
        "| 이수구분 | 폐강 기준 | 비고 |\n"
        "|---|---|---|\n"
        "| 전공선택 | 10명 미만 | 입학정원 30명 미만 |\n"
        "| 전공선택 | 15명 미만 | 입학정원 30-60명 미만 |"
    ]


def test_표_제목_행과_두_줄_머리():
    block = T(
        [
            ["[ 학과별 전공 이수학점 ]", None, None, None],
            ["학과명", "교양필수", None, "졸업학점"],
            [None, "공통", "균형", None],
            ["인공지능데이터사이언스학과", "12", "9", "130"],
        ],
        spans={(0, 0): (1, 4), (1, 0): (2, 1), (1, 1): (1, 2), (1, 3): (2, 1)},
    )
    assert render_table(block) == [
        "[ 학과별 전공 이수학점 ]\n"
        "| 학과명 | 교양필수 > 공통 | 교양필수 > 균형 | 졸업학점 |\n"
        "|---|---|---|---|\n"
        "| 인공지능데이터사이언스학과 | 12 | 9 | 130 |"
    ]


def test_표_세_줄_머리():
    # 편람 p37: 교양필수 > 학문 > 기초 처럼 열 제목이 세 줄에 걸친 표
    block = T(
        [
            ["학과명", "교양필수", None, "전공영역", None, "졸업학점"],
            [None, "공통", "학문", "기초", "필수", None],
            [None, None, "기초", "(A)", "(B)", None],
            ["국어국문학과", "12", "6", "0", "21", "130"],
        ],
        spans={(0, 0): (3, 1), (0, 1): (1, 2), (0, 3): (1, 2), (0, 5): (3, 1), (1, 1): (2, 1)},
    )
    [piece] = render_table(block)
    assert piece.splitlines() == [
        "| 학과명 | 교양필수 > 공통 | 교양필수 > 학문 > 기초 | 전공영역 > 기초 > (A) "
        "| 전공영역 > 필수 > (B) | 졸업학점 |",
        "|---|---|---|---|---|---|",
        "| 국어국문학과 | 12 | 6 | 0 | 21 | 130 |",
    ]


def test_표_첫_행만_묶인_제목이면_한_줄_머리():
    # 편람 p34 표: "구분"이 세 열을 덮지만 나머지 열 제목은 한 행뿐 → 둘째 행은 자료
    block = T(
        [
            ["구분", None, "이수과목"],
            ["교양", "공통필수", "7과목"],
            ["교양", "계열별 필수", "균형교양 9학점"],
        ],
        spans={(0, 0): (1, 2)},
    )
    [piece] = render_table(block)
    assert piece.splitlines()[0] == "| 구분 | 구분 | 이수과목 |"
    assert piece.splitlines()[2] == "| 교양 | 공통필수 | 7과목 |"


def test_표_셀의_줄바꿈과_세로줄_기호():
    block = T([["학과", "비고"], ["인공지능\n융합", "A|B"]])
    assert render_table(block)[0].splitlines()[2] == "| 인공지능 융합 | A\\|B |"


def test_긴_표는_머리행을_반복해_나눈다():
    rows: list[list[str | None]] = [["학과", "전화"]]
    rows += [[f"학과{i:02d}", f"{3000 + i}"] for i in range(40)]
    pieces = render_table(T(rows), max_chars=200)
    assert len(pieces) > 1
    for piece in pieces:
        assert piece.startswith("| 학과 | 전화 |\n|---|---|\n")
        assert len(piece) <= 200
    assert sum(len(p.splitlines()) - 2 for p in pieces) == 40
    sizes = [len(p) for p in pieces]
    assert min(sizes) >= max(sizes) * 0.6  # 마지막 조각만 짧게 남지 않는다


def test_한_칸짜리_표는_본문_줄로_다룬다():
    box = T([["※ 유의사항\n수강신청 전에 확인할 것"]])
    assert is_layout_box(box)
    assert [line.text for line in table_lines(box)] == ["※ 유의사항", "수강신청 전에 확인할 것"]


TOC = [
    TocEntry(title="2026학년도 학사일정", page=3),
    TocEntry(title="1. 수강신청 안내", page=5),
    TocEntry(title="5. 재수강 안내", page=7),
    TocEntry(title="6. 동일 교양 과목 안내", page=7),
    TocEntry(title="17. Lecture Schedule for International Students", page=8),
]
SKIP = re.compile("International Students")


CHAPTER_BLOCKS = [
    L(1, "2026학년도 1학기 수강편람"),
    L(2, "< 차 례 >"),
    L(3, "2026학년도 학사일정"),
    L(3, "3(화) 1학기 개강"),
    L(3, "- 3 -"),
    L(5, "1. 수강신청 안내"),
    L(5, "본 편람의 안내와 강의시간표를 면밀히 검토하여"),
    L(5, "숙지한 후 수강신청을 한다."),
    L(5, "1. 개강일 : 2026년 3월 3일(화)"),
    L(6, "2. 수강신청 일정"),
    L(6, "가. 복학생도 학년별로 정해진 기간에 수강신청해야 한다."),
    L(7, "5. 재수강 안내"),
    L(7, "1. 재수강은 C+ 이하 과목만 할 수 있다."),
    L(7, "6. 동일 교양 과목 안내"),
    L(7, "1. 동일 교양 과목은 한 번만 인정한다."),
    L(8, "17. Lecture Schedule for International Students"),
    L(8, "Course list"),
]


def test_청크_장_구역_쪽_번호():
    # 짧은 구역 합치기를 끄고(min_chars=10) 구역 경로·ID만 본다
    chunks = build_chunks(CHAPTER_BLOCKS, TOC, HID, last_page=8, skip_chapters=SKIP, min_chars=10)
    assert [(c.id, c.section_path, c.content) for c in chunks] == [
        ("HANDBOOK-2026-1:p3:c1", "2026학년도 학사일정", "3(화) 1학기 개강"),
        (
            "HANDBOOK-2026-1:p5:c1",
            "1. 수강신청 안내",
            "본 편람의 안내와 강의시간표를 면밀히 검토하여 숙지한 후 수강신청을 한다.",
        ),
        (
            "HANDBOOK-2026-1:p5:c2",
            "1. 수강신청 안내 > 1. 개강일",
            "1. 개강일 : 2026년 3월 3일(화)",
        ),
        (
            "HANDBOOK-2026-1:p6:c1",
            "1. 수강신청 안내 > 2. 수강신청 일정",
            "2. 수강신청 일정\n가. 복학생도 학년별로 정해진 기간에 수강신청해야 한다.",
        ),
        (
            "HANDBOOK-2026-1:p7:c1",
            "5. 재수강 안내 > 1. 재수강은 C+ 이하 과목만 할 수 있다.",
            "1. 재수강은 C+ 이하 과목만 할 수 있다.",
        ),
        (
            "HANDBOOK-2026-1:p7:c2",
            "6. 동일 교양 과목 안내 > 1. 동일 교양 과목은 한 번만 인정한다.",
            "1. 동일 교양 과목은 한 번만 인정한다.",
        ),
    ]
    assert all(c.kind is ChunkKind.TEXT and c.handbook_id == HID for c in chunks)


def test_짧은_구역은_같은_장_안에서만_합친다():
    chunks = build_chunks(CHAPTER_BLOCKS, TOC, HID, last_page=8, skip_chapters=SKIP)
    assert [(c.id, c.section_path, c.page_end) for c in chunks] == [
        ("HANDBOOK-2026-1:p3:c1", "2026학년도 학사일정", 3),
        ("HANDBOOK-2026-1:p5:c1", "1. 수강신청 안내", 6),
        ("HANDBOOK-2026-1:p7:c1", "5. 재수강 안내 > 1. 재수강은 C+ 이하 과목만 할 수 있다.", 7),
        (
            "HANDBOOK-2026-1:p7:c2",
            "6. 동일 교양 과목 안내 > 1. 동일 교양 과목은 한 번만 인정한다.",
            7,
        ),
    ]
    assert chunks[1].content.startswith("본 편람의 안내와")
    assert chunks[1].content.endswith("가. 복학생도 학년별로 정해진 기간에 수강신청해야 한다.")


def test_쪽을_넘어_이어지는_문장은_시작_끝_쪽을_모두_남긴다():
    blocks = [
        L(5, "1. 수강신청 안내"),
        L(5, "가. 수강신청과 관련된 모든 시간은 본교 서버 시간을"),
        L(6, "기준으로 한다."),
    ]
    [chunk] = build_chunks(blocks, TOC, HID, last_page=8)
    assert (chunk.page_start, chunk.page_end) == (5, 6)
    assert chunk.content.endswith("본교 서버 시간을 기준으로 한다.")


def test_긴_구역은_최대_길이_안에서_항목_경계로_나눈다():
    item = "수강 변경 기간에 신청하지 않으면 학사경고 대상이 될 수 있으므로 반드시 확인한다. " * 2
    blocks = [L(5, "1. 수강신청 안내"), L(5, "6. 수강변경")]
    blocks += [L(5, f"{i}) {item}") for i in range(1, 9)]
    chunks = build_chunks(blocks, TOC, HID, last_page=8, min_chars=100, max_chars=300)
    assert len(chunks) > 1
    assert all(len(c.content) <= 300 for c in chunks)
    assert all(c.section_path == "1. 수강신청 안내 > 6. 수강변경" for c in chunks)
    assert all(re.match(r"^(6\. 수강변경\n)?\d\) ", c.content) for c in chunks)
    assert len({c.id for c in chunks}) == len(chunks)


def test_표는_같은_구역의_제목_설명과_한_청크가_된다():
    table = T([["이수구분", "폐강 기준"], ["교양선택", "20명 미만"]], page=5)
    blocks = [L(5, "1. 수강신청 안내"), L(5, "5. 폐강시점 및 기준"), L(5, "나. 폐강기준"), table]
    [chunk] = build_chunks(blocks, TOC, HID, last_page=8)
    assert chunk.kind is ChunkKind.TABLE
    assert chunk.section_path == "1. 수강신청 안내 > 5. 폐강시점 및 기준"
    assert chunk.content == (
        "5. 폐강시점 및 기준\n나. 폐강기준\n"
        "| 이수구분 | 폐강 기준 |\n|---|---|\n| 교양선택 | 20명 미만 |"
    )


def test_제목_줄만_따로_남기지_않는다():
    rows: list[list[str | None]] = [["학과", "전화"]]
    rows += [[f"학과{i:02d}", f"{3000 + i}"] for i in range(30)]
    blocks = [L(5, "1. 수강신청 안내"), L(5, "2. 학과 사무실"), T(rows, page=5)]
    chunks = build_chunks(blocks, TOC, HID, last_page=8, min_chars=100, max_chars=400)
    assert len(chunks) > 1
    assert chunks[0].content.startswith("2. 학과 사무실\n| 학과 | 전화 |")
    assert all(c.kind is ChunkKind.TABLE for c in chunks)
    assert all(len(c.content) <= 400 for c in chunks)


def test_구역은_짧은_꼬리_없이_고르게_나눈다():
    # 제목 + 85자 항목 4개(약 360자): 앞에서부터 채우면 3개 + 1개(짧은 꼬리)가 되지만 2개 + 2개로 나눈다
    item = "가" * 82
    blocks = [L(5, "1. 수강신청 안내"), L(5, "6. 수강변경")]
    blocks += [L(5, f"{i}) {item}") for i in range(1, 5)]
    chunks = build_chunks(blocks, TOC, HID, last_page=8, min_chars=200, max_chars=300)
    assert [c.content.count(") ") for c in chunks] == [2, 2]
    assert chunks[0].content.startswith("6. 수강변경\n1) ")


def test_장식_기호가_붙은_하위_구역_제목은_본문에서_뺀다():
    toc = [
        TocEntry(title="7. 입학년도별 교과과정 안내", page=34),
        TocEntry(title="2026학년도 입학자 교과과정", page=34, sub=True),
    ]
    blocks = [
        L(34, "7. 입학년도별 교과과정 안내"),
        L(34, "\u275a 2026학년도 입학자 교과과정"),
        L(34, "1. 졸업 기준"),
        L(34, "가. 졸업에 필요한 최저 학점은 130학점이다."),
    ]
    [chunk] = build_chunks(blocks, toc, HID, last_page=34)
    assert chunk.section_path == (
        "7. 입학년도별 교과과정 안내 > 2026학년도 입학자 교과과정 > 1. 졸업 기준"
    )
    assert chunk.content == "1. 졸업 기준\n가. 졸업에 필요한 최저 학점은 130학점이다."


def test_로마_숫자_제목은_과정마다_구역을_나눈다():
    toc = [TocEntry(title="9. 마이크로디그리 이수 안내", page=73)]
    blocks = [
        L(73, "9. 마이크로디그리 이수 안내"),
        L(73, "\u2160. [연계융합형] 머신러닝 과정"),
        L(73, "2. 이수학점 : 12학점"),
        L(73, "6. 관련문의 : 학사지원과"),
        L(74, "\u2161. [산학연계형] 스마트도시물관리"),
        L(74, "2. 이수학점 : 12학점"),
    ]
    chunks = build_chunks(blocks, toc, HID, last_page=74)
    # 과정 안의 짧은 구역은 합치지만, 다른 과정과는 합치지 않는다
    assert [(c.id, c.section_path, c.content) for c in chunks] == [
        (
            "HANDBOOK-2026-1:p73:c1",
            "9. 마이크로디그리 이수 안내 > \u2160. [연계융합형] 머신러닝 과정",
            "\u2160. [연계융합형] 머신러닝 과정\n2. 이수학점 : 12학점\n6. 관련문의 : 학사지원과",
        ),
        (
            "HANDBOOK-2026-1:p74:c1",
            "9. 마이크로디그리 이수 안내 > \u2161. [산학연계형] 스마트도시물관리",
            "\u2161. [산학연계형] 스마트도시물관리\n2. 이수학점 : 12학점",
        ),
    ]


def test_제목만_남은_짧은_청크는_같은_구역의_뒤_청크에_붙인다():
    # 편람 p62: "3." 아래 항목이 다시 "1."로 시작해 "3." 제목 줄만 남는 경우
    toc = [
        TocEntry(title="7. 입학년도별 교과과정 안내", page=61),
        TocEntry(title="2020학년도 입학자 교과과정", page=61, sub=True),
    ]
    rows: list[list[str | None]] = [["과목", "학점"]]
    rows += [[f"과목{i:02d}", "3"] for i in range(65)]
    blocks = [
        L(61, "7. 입학년도별 교과과정 안내"),
        L(61, "2020학년도 입학자 교과과정"),
        L(62, "3. 교양선택(1영역) 과목 이수"),
        L(62, "1. 아래 단과대학의 학생은 지정 학기에 반드시 이수해야 한다."),
        T(rows, page=62),
    ]
    [chunk] = build_chunks(blocks, toc, HID, last_page=62)
    assert 800 < len(chunk.content) <= 1200  # 짧은 청크 합치기 상한(800)보다 길어도 붙인다
    assert chunk.content.startswith("3. 교양선택(1영역) 과목 이수\n1. 아래 단과대학")
    assert chunk.section_path == "7. 입학년도별 교과과정 안내 > 2020학년도 입학자 교과과정"


def test_장_첫머리_소개는_바로_뒤_과정에_붙인다():
    toc = [TocEntry(title="15. 연계·융합전공 안내", page=113)]
    blocks = [
        L(113, "15. 연계·융합전공 안내"),
        L(113, "15-1. AI연계융합전공(프로그램) 안내"),
        L(113, "\u2160. [AI반도체프로그램]"),
        L(
            113,
            "1. AI반도체프로그램이란? AI반도체는 인공지능 알고리즘 처리를 위해 설계된 반도체다.",
        ),
    ]
    [chunk] = build_chunks(blocks, toc, HID, last_page=113)
    assert chunk.section_path == "15. 연계·융합전공 안내"
    assert chunk.content.startswith(
        "15-1. AI연계융합전공(프로그램) 안내\n\u2160. [AI반도체프로그램]"
    )


def _list_cell(row, col, lines, fill=0.4, top=100.0, rowspan=1):
    return TableCell(
        row=row,
        col=col,
        rowspan=rowspan,
        text="\n".join(lines),
        lines=[CellLine(top=top + 10 * i, fill=fill, text=t) for i, t in enumerate(lines)],
    )


def _calendar(fill=0.4, event_top=100.0):
    cells = [
        _list_cell(0, 0, ["년도"]),
        _list_cell(0, 1, ["월"]),
        _list_cell(0, 2, ["일자"]),
        _list_cell(0, 3, ["학사일정"]),
        _list_cell(1, 0, ["2026"], rowspan=2),
        _list_cell(1, 1, ["2"]),
        _list_cell(1, 2, ["20(금)", "23(월)"]),
        _list_cell(1, 3, ["제 84회 학위수여식", "입학식"], fill=fill, top=event_top),
        _list_cell(2, 1, ["3"]),
        _list_cell(2, 2, ["3(화)"]),
        _list_cell(2, 3, ["1학기 개강"]),
    ]
    return TableBlock(page=3, n_rows=3, n_cols=4, cells=cells)


def test_목록형_행은_줄마다_하위_행으로_나눈다():
    [piece] = render_table(split_list_rows(_calendar()))
    assert piece.splitlines()[2:] == [
        "| 2026 | 2 | 20(금) | 제 84회 학위수여식 |",
        "| 2026 | 2 | 23(월) | 입학식 |",
        "| 2026 | 3 | 3(화) | 1학기 개강 |",
    ]


@pytest.mark.parametrize(
    "block",
    [_calendar(fill=0.95), _calendar(event_top=105.0)],
    ids=["셀을_채운_줄은_꺾인_글", "줄_높이가_다름"],
)
def test_목록형이_아니면_행을_나누지_않는다(block):
    assert split_list_rows(block) == block
    assert "| 2026 | 2 | 20(금) 23(월) |" in render_table(block)[0]


def test_임베딩_입력은_구역_경로를_앞에_붙인다():
    [chunk] = build_chunks([L(5, "1. 수강신청 안내"), L(5, "본문")], TOC, HID, last_page=8)
    assert embedding_text(chunk) == "1. 수강신청 안내\n본문"
