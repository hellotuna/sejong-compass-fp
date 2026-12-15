"""시연용 가상 성적표(엑셀)를 만든다. 실제 학생의 성적이 아니다.

가상 학생: 인공지능데이터사이언스학과 2025학년도 신입학, 4학기를 마치고 다음 학기에 3학년.
실행: uv run python -m scripts.make_demo_transcript  → data/demo/demo_transcript.xlsx
"""

from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).resolve().parents[1] / "data" / "demo" / "demo_transcript.xlsx"
HEADER = (
    "순번", "년도", "학기", "학수번호", "교과목명", "이수구분", "교직영역",
    "선택영역", "학점", "평가방식", "등급", "평점", "개설학과코드",
)  # fmt: skip
POINTS = {"A+": "4.5", "A0": "4.0", "B+": "3.5", "B0": "3.0", "C+": "2.5", "C0": "2.0"}
LIBERAL, MAJOR = "9005", "3516"

# (년도, 학기, 학수번호, 과목명, 이수구분, 영역, 학점, 등급)
ROWS = [
    ("2025", "1학기", "011614", "세종인을위한진로설계", "공필", None, 1, "P"),
    ("2025", "1학기", "012150", "비판적사고와창의적글쓰기", "공필", None, 3, "B+"),
    ("2025", "1학기", "011238", "우주자연인간", "공필", None, 1, "P"),
    ("2025", "1학기", "001357", "미적분학1", "기필", None, 3, "B0"),
    ("2025", "1학기", "011300", "고급프로그래밍활용", "기필", None, 3, "A0"),
    ("2025", "1학기", "007330", "확률및통계", "전공기초", None, 3, "B+"),
    ("2025", "1학기", "009912", "C프로그래밍및실습", "전공기초", None, 3, "A0"),
    ("2025", "2학기", "011839", "세종인을위한전공탐색", "공필", None, 1, "P"),
    ("2025", "2학기", "009068", "서양철학:쟁점과토론", "공필", None, 3, "B0"),
    ("2025", "2학기", "011304", "대학영어", "공필", None, 2, "A0"),
    ("2025", "2학기", "011320", "인공지능과빅데이터", "기필", None, 3, "A+"),
    ("2025", "2학기", "009913", "고급C프로그래밍및실습", "전공기초", None, 3, "B+"),
    ("2025", "2학기", "001725", "선형대수", "전공기초", None, 3, "C0"),
    ("2025", "2학기", "000304", "공업수학1", "전공기초", None, 3, "B0"),
    ("2026", "1학기", "010142", "데이터분석개론", "전필", None, 3, "A0"),
    ("2026", "1학기", "011488", "자료구조및실습", "전필", None, 3, "B+"),
    ("2026", "1학기", "011499", "인공지능수학", "전필", None, 3, "B+"),
    ("2026", "1학기", "006237", "웹프로그래밍", "전선", None, 3, "A0"),
    ("2026", "1학기", "009955", "이산수학및프로그래밍", "전선", None, 3, "C+"),
    ("2026", "1학기", "011312", "경영학", "균필", "경제와사회", 3, "B+"),
    ("2026", "2학기", "011259", "기계학습개론", "전필", None, 3, "A+"),
    ("2026", "2학기", "009954", "알고리즘및실습", "전필", None, 3, "B0"),
    ("2026", "2학기", "003278", "컴퓨터구조", "전필", None, 3, "B+"),
    ("2026", "2학기", "010143", "데이터시각화", "전선", None, 3, "A0"),
    ("2026", "2학기", "011319", "현대예술의이해", "균필", "문화와예술", 3, "A0"),
    ("2026", "2학기", "012151", "창업과기업가정신", "공필", None, 1, "P"),
]


def build() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "기이수성적"
    ws.append(["기이수성적 (시연용 가상 데이터)"])
    ws.append([" "])
    ws.append(list(HEADER))
    for i, (year, season, code, name, ctype, area, credits, grade) in enumerate(ROWS, 1):
        passed = grade == "P"
        dept = MAJOR if ctype in ("전필", "전선", "전공기초") else LIBERAL
        ws.append(
            [
                i, year, season, code, name, ctype, None, area, str(credits),
                "P/NP" if passed else "GRADE", grade, None if passed else POINTS[grade], dept,
            ]
        )  # fmt: skip
    widths = {"D": 10, "E": 28, "F": 10, "H": 12, "M": 12}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    return wb


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    build().save(OUT)
    print(f"{len(ROWS)}과목 저장: {OUT}")


if __name__ == "__main__":
    main()
