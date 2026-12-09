"""이수구분 원문 → 표준 `CompletionType`.

출처
- 성적표 약어: 전필·전선·공필·교선·기필·교양 (기이수성적조회 엑셀). 근거 없는 약어는 추측해 넣지 않는다(→ 미상 + 경고)
- 개설강좌 전체 명칭: course_offerings.completion_type (docs/reports/offerings-check-2026-1.md)
- 예전 명칭: 수강편람 2026-1 p4 "5. 교양 이수구분 소급 적용(2022학년도 입학자부터 적용된 이수구분을 2021학년도 이전 입학자에 소급)":
  중핵필수·교양필수 → 공통교양필수 / 중핵필수선택·자유선택교양·교양선택(1영역)·교양선택(2영역) → 교양선택 /
  전공기초교양·학문기초교양 → 학문기초교양필수
- 이수구분이 바뀐 과목은 바뀌기 전 성적을 종전 이수구분으로 인정한다(p28 4.) → 성적표 표기를 그대로 정규화만 한다.
"""

from core.models import CompletionType as CT

_MAP: dict[str, CT] = {
    # 전공
    "전필": CT.MAJOR_REQUIRED,
    "전공필수": CT.MAJOR_REQUIRED,
    "전선": CT.MAJOR_ELECTIVE,
    "전공선택": CT.MAJOR_ELECTIVE,
    "전공기초": CT.MAJOR_BASIC,
    # 교양 필수
    "공필": CT.COMMON_LIBERAL_REQUIRED,
    "공통교양필수": CT.COMMON_LIBERAL_REQUIRED,
    "교양필수": CT.COMMON_LIBERAL_REQUIRED,
    "중핵필수": CT.COMMON_LIBERAL_REQUIRED,
    "균필": CT.BALANCED_LIBERAL_REQUIRED,
    "균형교양필수": CT.BALANCED_LIBERAL_REQUIRED,
    "기필": CT.BASIC_LIBERAL_REQUIRED,
    "학문기초교양필수": CT.BASIC_LIBERAL_REQUIRED,
    "학문기초교양": CT.BASIC_LIBERAL_REQUIRED,
    "전공기초교양": CT.BASIC_LIBERAL_REQUIRED,
    # 교양 선택
    "교선": CT.LIBERAL_ELECTIVE,
    "교양선택": CT.LIBERAL_ELECTIVE,
    "교양선택(1영역)": CT.LIBERAL_ELECTIVE,
    "교양선택(2영역)": CT.LIBERAL_ELECTIVE,
    "중핵필수선택": CT.LIBERAL_ELECTIVE,
    "자유선택교양": CT.LIBERAL_ELECTIVE,
    # 기타
    "교직": CT.TEACHING,
    "ROTC": CT.ROTC,
}

# 구분 없이 "교양"만 적힌 경우(외부 인정 학점 등): 교양선택으로 계산하고 경고한다 (decisions 2026-12-09)
AMBIGUOUS_LIBERAL = "교양"


def normalize_completion_type(raw: str | None) -> CT:
    key = "".join((raw or "").split())  # 공백 제거
    if key == AMBIGUOUS_LIBERAL:
        return CT.LIBERAL_ELECTIVE
    return _MAP.get(key, CT.UNKNOWN)


def is_ambiguous(raw: str | None) -> bool:
    return "".join((raw or "").split()) == AMBIGUOUS_LIBERAL
