"""st.session_state 키를 한곳에서 관리한다. 개인 데이터는 세션에만 있고 DB·캐시에 넣지 않는다."""

import streamlit as st

from core.models import ParseResult, StudentProfile

CONSENT = "consent"
PROFILE = "profile"  # 확정된 StudentProfile
TRANSCRIPT = "transcript"  # 확정된 ParseResult
DRAFT_TRANSCRIPT = "draft_transcript"  # (file_id, ParseResult | 오류 문구) — 확정 전 미리보기
EDITING = "editing"
MESSAGES = "messages"  # 상담 기록 [(질문, Answer)]
QUESTION_COUNT = "question_count"  # 이 세션에서 보낸 질문 수


def is_confirmed() -> bool:
    return isinstance(st.session_state.get(PROFILE), StudentProfile) and isinstance(
        st.session_state.get(TRANSCRIPT), ParseResult
    )


def confirmed_profile() -> StudentProfile | None:
    return st.session_state.get(PROFILE)


def confirmed_transcript() -> ParseResult | None:
    return st.session_state.get(TRANSCRIPT)


def confirm(profile: StudentProfile, transcript: ParseResult) -> None:
    st.session_state[PROFILE] = profile
    st.session_state[TRANSCRIPT] = transcript
    st.session_state[EDITING] = False
    st.session_state.pop(DRAFT_TRANSCRIPT, None)
    st.session_state.pop(MESSAGES, None)  # 이전 학사 정보로 한 상담은 남기지 않는다


def clear_all() -> None:
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state[CONSENT] = False
