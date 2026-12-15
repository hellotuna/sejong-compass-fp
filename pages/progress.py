"""② 학업현황: 졸업요건 대비 이수 학점, 미이수 필수과목, 재수강 후보 (LLM 없음)."""

import pandas as pd
import streamlit as st

from core.progress import BucketProgress, num
from ui import resources
from ui.analysis import load_progress
from ui.gate import require_confirmed

st.title("📊 학업현황")
require_confirmed()
profile, transcript, rule, p = load_progress()
label = resources.get_settings().HANDBOOK_DISPLAY_LABEL

st.caption(f"{rule.dept_name} {profile.admission_year}학년도 입학자 졸업요건 기준 (단일전공)")
c1, c2, c3, c4 = st.columns(4)
c1.metric("이수 학점", num(p.total_earned))
c2.metric("졸업 학점", num(p.total_required))
c3.metric("남은 학점", num(p.total_remaining))
c4.metric(
    "졸업인증",
    f"{len(p.certifications_passed)} / {p.certifications_required}"
    if p.certifications_required
    else "면제",
)
ratio = min(float(p.total_earned / p.total_required), 1.0)
st.progress(ratio, text=f"졸업까지 {ratio:.0%}")


def show_bucket(b: BucketProgress) -> None:
    with st.container(border=True):
        st.markdown(f"**{b.label}** {'✅' if b.done else ''}")
        st.progress(
            min(float(b.earned / b.required), 1.0) if b.required else 1.0,
            text=f"{num(b.earned)} / {num(b.required)}학점"
            + (f" · {num(b.remaining)}학점 남음" if b.remaining else " · 학점 충족"),
        )
        if b.areas_required:
            text = f"영역 {len(b.areas_done)}/{b.areas_required}개"
            if b.areas_done:
                text += f" · 이수: {', '.join(b.areas_done)}"
            if b.areas_remaining:
                text += f" · 들을 수 있는 영역: {', '.join(b.areas_open)}"
            st.caption(text)
        must = [c.name for c in b.missing_courses if c.mandatory]
        if must:
            st.markdown("미이수 필수: " + " ".join(f":red-badge[{n}]" for n in must))
        guide = [c.name for c in b.missing_courses if not c.mandatory]
        if guide and not b.done:
            st.caption("교과과정상 안내 과목 중 미이수: " + ", ".join(guide))
        if b.checks:
            with st.expander("별도 확인 필요"):
                for m in b.checks:
                    st.caption(m.replace("~", "\\~"))


st.subheader("이수구분별 현황")
cols = st.columns(2)
for i, b in enumerate(p.buckets):
    with cols[i % 2]:
        show_bucket(b)
if p.other_earned:
    st.caption(f"위 구분에 들지 않는 인정 학점(교양선택 등): {num(p.other_earned)}학점")

st.subheader("재수강 후보")
if p.retakes:
    st.caption("C+ 이하 과목입니다. 재수강 성적 상한과 횟수 제한은 AI 상담에서 물어보세요.")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "과목명": r.course_name,
                    "이수 학기": r.term,
                    "등급": r.grade,
                    "학점": num(r.credits),
                }
                for r in p.retakes
            ]
        ),
        hide_index=True,
        width="stretch",
    )
else:
    st.caption("C+ 이하 과목이 없습니다.")

if p.notices:
    with st.expander("알아 두세요"):
        for n in p.notices:
            st.markdown("- " + n.replace("~", "\\~"))
st.caption(f"근거: {label} {', '.join(map(str, p.handbook_pages))}쪽")
st.page_link("pages/chat.py", label="AI 상담에서 다음 학기 과목 추천받기", icon="💬")
