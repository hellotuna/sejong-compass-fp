"""진입점: 설정 로드, 공통 사이드바, 페이지 이동."""

import logging

import streamlit as st
from pydantic import ValidationError

from ui import resources, state

log = logging.getLogger(__name__)

DISCLAIMER = (
    "이 서비스의 분석·추천은 참고용입니다. 최종 확인은 학교 공식 공지와 수강편람 기준으로 하세요."
)
CONSENT_TEXT = (
    "입력한 학과·입학년도·성적은 이 브라우저 세션에만 보관되고 서버 DB에 저장하지 않습니다. "
    "새로고침하거나 세션이 끝나면 사라집니다. 이름·학번은 받지 않습니다. "
    "AI 상담에서는 질문과 학과·입학년도·학년·남은 학점·최대 신청 학점·미이수·재수강 가능 과목 이름 요약이 Google Gemini로 전송됩니다"
    "(성적 등급과 성적표 원본은 보내지 않습니다). 질문에 이름·학번 등 개인정보를 쓰지 마세요."
)

st.set_page_config(page_title="세종대 AI 수강 나침반", page_icon="🧭", layout="wide")

try:
    settings = resources.get_settings()
except ValidationError as e:
    # 입력값(input)은 보여주지 않고 어떤 설정이 잘못됐는지만 표시한다.
    fields = ", ".join(str(err["loc"][0]) for err in e.errors())
    st.error(
        f"설정 오류로 시작할 수 없습니다: {fields} 값을 확인하세요. "
        "(.streamlit/secrets.toml.example 참고)"
    )
    st.stop()

st.session_state.setdefault(state.CONSENT, False)


def offering_count_text() -> str:
    if not settings.has_supabase:
        return "DB 설정이 없어 개설강좌를 조회하지 못했습니다."
    try:
        n = resources.offering_count(settings.PLANNING_DATA_TERM)
    except Exception as e:  # 원본 예외 메시지에 요청 정보가 섞일 수 있어 화면에는 내지 않는다
        log.warning("개설강좌 조회 실패: %s", type(e).__name__)
        return "개설강좌 조회 실패 — secrets 설정과 네트워크를 확인하세요."
    return f"{settings.PLANNING_DISPLAY_TERM} 개설강좌 {n:,}건"


def dept_name(code: str) -> str:
    try:
        return next((d.name for d in resources.departments() if d.code == code), code)
    except Exception:
        return code


def input_summary() -> None:
    profile, transcript = state.confirmed_profile(), state.confirmed_transcript()
    if not (profile and transcript):
        st.caption("입력한 정보 없음 — '정보 입력'에서 확정하세요.")
        return
    st.markdown(
        f"**{dept_name(profile.dept_code)}** · {profile.admission_year}학년도 입학 · "
        f"다음 학기 {profile.next_term_grade}학년"
        + ("(초과학기)" if profile.extra_semester else "")
    )
    st.caption(f"성적 {len(transcript.rows)}과목 · 인정 {transcript.earned_credits}학점")


pages = [
    st.Page("pages/input.py", title="정보 입력", icon="📝", default=True),
    st.Page("pages/progress.py", title="학업현황", icon="📊"),
    st.Page("pages/chat.py", title="AI 상담", icon="💬"),
]
nav = st.navigation(pages)

with st.sidebar:
    st.markdown(f"**다음 학기: {settings.PLANNING_DISPLAY_TERM}**")
    st.caption(offering_count_text())
    st.divider()
    input_summary()
    st.checkbox("개인정보 처리 안내에 동의합니다", key=state.CONSENT, help=CONSENT_TEXT)
    st.caption(CONSENT_TEXT)
    st.button("내 정보 지우기", on_click=state.clear_all, width="stretch")
    st.divider()
    st.caption(f"⚠️ {DISCLAIMER}")

st.caption(f"다음 학기: {settings.PLANNING_DISPLAY_TERM} · {DISCLAIMER}")

nav.run()
