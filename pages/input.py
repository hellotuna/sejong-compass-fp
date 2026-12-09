"""① 정보 입력: 학사 정보 + 성적표 → 미리보기 → 확정.

개인 데이터(프로필·성적)는 st.session_state에만 둔다. 업로드 파일 원본은 저장하지 않는다.
"""

import logging

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from core.models import (
    AdmissionType,
    Certification,
    ParseResult,
    SecondMajor,
    SecondMajorType,
    StudentProfile,
    StudentType,
)
from core.profile import eligibility_errors, profile_notices
from core.transcript import (
    MAX_FILE_BYTES,
    TranscriptError,
    apply_course_matches,
    completed_regular_terms,
    parse,
    suggest_standing,
)
from ui import resources, state

log = logging.getLogger(__name__)
settings = resources.get_settings()
DISPLAY_YEAR = int(settings.PLANNING_DISPLAY_TERM[:4])
DEPT_SECOND_MAJORS = (SecondMajorType.DOUBLE, SecondMajorType.MINOR)

st.title("📝 정보 입력")
st.caption(
    "서비스를 이용하려면 학사 정보와 성적표를 모두 입력하고 **확정**해야 합니다. "
    "입력한 정보는 이 브라우저 세션에만 보관됩니다."
)


# ------------------------------------------------------------------ 확정된 상태
def show_confirmed() -> None:
    profile, transcript = state.confirmed_profile(), state.confirmed_transcript()
    st.success("확정된 정보로 학업현황과 AI 상담을 이용할 수 있습니다.")
    names = {d.code: d.name for d in _departments()}
    c1, c2, c3 = st.columns(3)
    c1.metric("주전공", names.get(profile.dept_code, profile.dept_code))
    c2.metric("입학년도", f"{profile.admission_year}학년도")
    c3.metric(
        f"{settings.PLANNING_DISPLAY_TERM} 학년",
        f"{profile.next_term_grade}학년" + (" (초과학기)" if profile.extra_semester else ""),
    )
    st.write(
        f"입학 구분: {profile.admission_type.value}"
        + (f"({profile.transfer_grade}학년 편입)" if profile.transfer_grade else "")
        + " · 다전공: "
        + (", ".join(f"{m.kind.value} {m.name}" for m in profile.second_majors) or "없음")
        + f" · 교직: {'이수' if profile.teacher_training else '해당 없음'}"
        + " · 졸업인증: "
        + (", ".join(c.value for c in profile.certifications) or "통과 없음")
    )
    for n in profile_notices(profile):
        st.warning(n)
    st.caption(f"성적 {len(transcript.rows)}과목 · 인정 {transcript.earned_credits}학점")
    with st.expander("성적표 보기"):
        preview_transcript(transcript)
    c1, c2, c3 = st.columns(3)
    c1.button("수정하기", on_click=lambda: st.session_state.update({state.EDITING: True}))
    c2.page_link("pages/progress.py", label="학업현황 보기", icon="📊")
    c3.page_link("pages/chat.py", label="AI 상담하기", icon="💬")


# ------------------------------------------------------------------ 공통 위젯
def _departments():
    try:
        return resources.departments()
    except Exception as e:
        log.warning("학과 목록 조회 실패: %s", type(e).__name__)
        st.error("학과 목록을 불러오지 못했습니다. 잠시 후 다시 시도하세요.")
        st.stop()


def preview_transcript(result: ParseResult) -> None:
    df = pd.DataFrame(
        [
            {
                "학기": r.term,
                "학수번호": r.course_code,
                "과목명": r.course_name,
                "이수구분(원문)": r.completion_type_raw,
                "이수구분": r.completion_type.value,
                "학점": float(r.credits),
                "등급": r.grade,
                "학점 인정": r.earned,
                "비고": ", ".join(
                    x
                    for x, on in (("외부 인정", r.external), ("재수강으로 제외", r.superseded))
                    if on
                ),
            }
            for r in result.rows
        ]
    )
    st.dataframe(df, hide_index=True, width="stretch")


def load_transcript(uploaded) -> ParseResult | None:
    """업로드 파일을 세션에서 한 번만 파싱한다. 공유 캐시(st.cache_data)는 쓰지 않는다."""
    draft = st.session_state.get(state.DRAFT_TRANSCRIPT)
    if not (draft and draft[0] == uploaded.file_id):
        try:
            result: ParseResult | str = parse(uploaded.getvalue())
        except TranscriptError as e:
            result = str(e)
        if isinstance(result, ParseResult):
            try:
                codes = {r.course_code for r in result.rows}
                apply_course_matches(result, resources.get_repo().existing_course_codes(codes))
            except Exception as e:
                log.warning("학수번호 대조 실패: %s", type(e).__name__)
                result.warnings.append("교과목 DB와 학수번호를 대조하지 못했습니다(네트워크).")
        st.session_state[state.DRAFT_TRANSCRIPT] = (uploaded.file_id, result)
        draft = st.session_state[state.DRAFT_TRANSCRIPT]
    if isinstance(draft[1], str):
        st.error(draft[1])
        return None
    return draft[1]


# ------------------------------------------------------------------ 입력 폼
def show_form() -> None:
    prev = state.confirmed_profile()
    depts = _departments()
    scope = resources.support_scope()
    names = {d.code: d.name for d in depts}

    st.subheader("1. 학사 정보")
    student_type = st.radio(
        "학생 구분",
        list(StudentType),
        format_func=lambda t: t.value,
        horizontal=True,
        index=list(StudentType).index(prev.student_type) if prev else 0,
    )
    if student_type is not StudentType.DOMESTIC_REGULAR:
        st.error("국내 정규 학생만 지원합니다. 외국인 유학생·교환학생은 지원 대상이 아닙니다.")
        return

    codes = sorted(names, key=lambda c: (c not in scope.years_by_dept, names[c]))
    dept_code = st.selectbox(
        "주전공 학과",
        codes,
        index=codes.index(prev.dept_code) if prev and prev.dept_code in codes else None,
        format_func=lambda c: names[c] + ("" if c in scope.years_by_dept else " (준비 중)"),
        placeholder="학과를 선택하세요",
    )
    years = sorted(scope.years_by_dept.get(dept_code or "", []), reverse=True) or list(
        range(DISPLAY_YEAR, DISPLAY_YEAR - 20, -1)
    )
    admission_year = st.selectbox(
        "입학년도 (학번 앞 두 자리, 예: 18학번 → 2018)",
        years,
        index=years.index(prev.admission_year) if prev and prev.admission_year in years else None,
        placeholder="입학년도를 선택하세요",
    )
    admission_type = st.radio(
        "입학 구분",
        list(AdmissionType),
        format_func=lambda t: t.value,
        horizontal=True,
        index=list(AdmissionType).index(prev.admission_type) if prev else 0,
    )
    transfer_grade = None
    if admission_type is AdmissionType.TRANSFER:
        transfer_grade = st.selectbox(
            "편입 학년",
            [2, 3],
            index=[2, 3].index(prev.transfer_grade)
            if prev and prev.transfer_grade in (2, 3)
            else 1,
        )

    prev_kinds = [m.kind for m in prev.second_majors] if prev else []
    kinds = st.pills(
        "다전공 (해당하는 것 모두 선택)",
        list(SecondMajorType),
        selection_mode="multi",
        default=prev_kinds,
        format_func=lambda k: k.value,
    )
    second_majors: list[SecondMajor] = []
    name_missing = False
    for kind in kinds:
        old = next((m for m in prev.second_majors if m.kind is kind), None) if prev else None
        if kind in DEPT_SECOND_MAJORS:
            code = st.selectbox(
                f"{kind.value} 학과",
                sorted(names, key=names.get),
                index=sorted(names, key=names.get).index(old.dept_code)
                if old and old.dept_code in names
                else None,
                format_func=names.get,
                placeholder="학과를 선택하세요",
                key=f"in_sm_{kind.name}",
            )
            if code:
                second_majors.append(SecondMajor(kind=kind, name=names[code], dept_code=code))
            else:
                name_missing = True
        else:
            name = st.text_input(
                f"{kind.value} 이름",
                value=old.name if old else "",
                max_chars=100,
                key=f"in_sm_{kind.name}",
            ).strip()
            if name:
                second_majors.append(SecondMajor(kind=kind, name=name))
            else:
                name_missing = True
    teacher_training = st.checkbox("교직과정 이수", value=prev.teacher_training if prev else False)
    certifications = st.pills(
        "통과한 졸업인증 (해당하는 것 모두 선택)",
        list(Certification),
        selection_mode="multi",
        default=prev.certifications if prev else [],
        format_func=lambda c: c.value,
        help=(
            "졸업인증제(수강편람 p15): 2023학년도 이후 입학자는 영어·고전독서·소프트웨어코딩 중 2개 이상, "
            "2022학년도 이전 입학자는 영어·고전독서 모두 통과해야 합니다. 편입생은 면제입니다."
        ),
    )

    st.subheader("2. 성적표")
    st.caption(
        "학사정보시스템 '기이수성적조회'에서 내려받은 엑셀(.xlsx)을 올려 주세요. "
        "이름·학번 열이 있으면 읽지 않고 버립니다. 파일은 저장하지 않습니다."
    )
    consent = st.session_state.get(state.CONSENT, False)
    if not consent:
        st.warning("성적표를 올리려면 사이드바의 개인정보 처리 안내에 동의해 주세요.")
    uploaded = st.file_uploader(
        "성적 엑셀",
        type=["xlsx"],
        disabled=not consent,
        max_upload_size=MAX_FILE_BYTES // 1024 // 1024,
    )
    transcript = load_transcript(uploaded) if uploaded else state.confirmed_transcript()
    if transcript is not None:
        if not uploaded:
            st.info("기존에 확정한 성적표를 사용합니다. 새 파일을 올리면 교체됩니다.")
        c1, c2, c3 = st.columns(3)
        c1.metric("과목", len(transcript.rows))
        c2.metric("인정 학점", f"{transcript.earned_credits}")
        c3.metric("이수 정규학기", completed_regular_terms(transcript.rows))
        for w in transcript.warnings:
            st.warning(w)
        preview_transcript(transcript)

    st.subheader(f"3. {settings.PLANNING_DISPLAY_TERM} 학년")
    program_years = scope.program_years(dept_code)
    standing = suggest_standing(
        transcript.rows if transcript else [], transfer_grade, program_years
    )
    use_prev = prev is not None and not uploaded
    st.caption(
        f"성적표의 정규학기 {standing.completed_regular_terms}개(계절학기 제외) 기준 제안: "
        f"{standing.grade}학년"
        + (" · 수업연한 초과" if standing.extra_semester else "")
        + f" (수업연한 {program_years}년)"
    )
    widget_key = f"{uploaded.file_id if uploaded else 'prev'}_{transfer_grade}_{program_years}"
    next_term_grade = st.number_input(
        f"{settings.PLANNING_DISPLAY_TERM}학기에 몇 학년인가요?",
        min_value=1,
        max_value=program_years,
        value=min(prev.next_term_grade, program_years) if use_prev else standing.grade,
        step=1,
        help="휴학·군복무 등으로 제안과 다르면 고쳐 주세요.",
        key=f"in_grade_{widget_key}",
    )
    extra_semester = st.checkbox(
        "수업연한 초과자(초과학기생)",
        value=prev.extra_semester if use_prev else standing.extra_semester,
        help=f"정규학기 {program_years * 2}개 이상을 이수하고 다시 등록한 학생입니다.",
        key=f"in_extra_{widget_key}",
    )

    # ---------------------------------------------------------------- 확정
    st.divider()
    problems: list[str] = []
    profile = None
    if dept_code is None or admission_year is None:
        problems.append("주전공 학과와 입학년도를 선택하세요.")
    if name_missing:
        problems.append("선택한 다전공의 학과·이름을 입력하세요.")
    if transcript is None:
        problems.append("성적표를 올려 주세요.")
    if dept_code is not None and admission_year is not None:
        try:
            profile = StudentProfile(
                student_type=student_type,
                dept_code=dept_code,
                admission_year=admission_year,
                admission_type=admission_type,
                transfer_grade=transfer_grade,
                next_term_grade=int(next_term_grade),
                extra_semester=extra_semester,
                certifications=list(certifications),
                second_majors=second_majors,
                teacher_training=teacher_training,
            )
            problems += eligibility_errors(profile, scope)
            for n in profile_notices(profile):
                st.warning(n)
        except ValidationError as e:
            problems += [err["msg"] for err in e.errors()]
    for p in problems:
        st.error(p)

    c1, c2 = st.columns([1, 4])
    if c1.button("확정", type="primary", disabled=bool(problems) or profile is None):
        state.confirm(profile, transcript)
        st.rerun()
    if prev and c2.button("취소"):
        st.session_state[state.EDITING] = False
        st.session_state.pop(state.DRAFT_TRANSCRIPT, None)
        st.rerun()


if state.is_confirmed() and not st.session_state.get(state.EDITING):
    show_confirmed()
else:
    show_form()
