"""학사 정보·성적표 확정 전에는 분석 화면을 쓰지 못하게 막는다."""

import streamlit as st

from ui import state


def require_confirmed() -> None:
    if state.is_confirmed():
        return
    st.info("먼저 **정보 입력**에서 학사 정보와 성적표를 입력하고 확정해 주세요.")
    st.page_link("pages/input.py", label="정보 입력으로 이동", icon="📝")
    st.stop()
