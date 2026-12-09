"""테스트용 가짜 성적 엑셀 (실제 성적 데이터 아님)."""

from io import BytesIO

from openpyxl import Workbook

HEADER = [
    "순번", "년도", "학기", "학수번호", "교과목명", "이수구분", "교직영역",
    "선택영역", "학점", "평가방식", "등급", "평점", "개설학과코드",
]  # fmt: skip


def make_row(i, year="2024", season="1학기", code="000001", name="가짜과목", ctype="전필",
             credits="3", grading="GRADE", grade="A0", point="4.0", dept="3516", area=None):  # fmt: skip
    return [
        float(i),
        year,
        season,
        code,
        name,
        ctype,
        None,
        area,
        credits,
        grading,
        grade,
        point,
        dept,
    ]


def make_xlsx(rows, header=HEADER, title_rows=(("기이수성적",), (" ",)), extra_before_header=()):
    wb = Workbook()
    ws = wb.active
    ws.title = "기이수성적"
    for t in title_rows:
        ws.append(list(t))
    for t in extra_before_header:
        ws.append(list(t))
    ws.append(list(header))
    ws.append([])  # 원본처럼 머리글 다음 빈 행
    for r in rows:
        ws.append(list(r))
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
