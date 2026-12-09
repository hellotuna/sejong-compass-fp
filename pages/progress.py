import streamlit as st

from ui.gate import require_confirmed

st.title("📊 학업현황")
require_confirmed()
st.info("준비 중입니다. 졸업요건 대비 이수 학점, 미이수 필수과목, 재수강 후보를 보여줄 화면입니다.")
