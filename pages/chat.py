import streamlit as st

from ui.gate import require_confirmed

st.title("💬 AI 상담")
require_confirmed()
st.info(
    "준비 중입니다. 다음 학기 수업 추천과 수강신청·학사규정 질문에 근거와 함께 답하는 화면입니다."
)
