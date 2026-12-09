import streamlit as st

st.title("📝 정보 입력")
st.info("준비 중입니다. 학과·입학년도·편입 여부를 고르고 성적 엑셀을 올리는 화면이 들어갑니다.")
if not st.session_state.get("consent"):
    st.caption("성적 업로드는 사이드바의 개인정보 처리 안내에 동의한 뒤 사용할 수 있습니다.")
