"""재사용 위젯: 추천 과목 카드, 수강편람 인용."""

import pandas as pd
import streamlit as st

from core.agent.orchestrator import Citation, CourseCard
from core.progress import RetakeCandidate, num


def _md(text: str) -> str:
    """수강편람 원문의 '~'가 취소선이 되지 않게 한다."""
    return text.replace("~", "\\~")


def course_cards(cards: list[CourseCard]) -> None:
    cols = st.columns(2)
    for i, card in enumerate(cards):
        c, s = card.candidate, card.candidate.section
        with cols[i % 2].container(border=True):
            st.markdown(f"**{c.name}** · {num(c.credits)}학점")
            area = f" ({c.area})" if c.area else ""
            st.markdown(f":blue-badge[{c.completion_type.value}{area}]")
            if s:
                when = s.schedule_text + (f" · {s.cyber}" if s.cyber else "")
                who = " · ".join(x for x in (s.professor, s.language) if x)
                st.caption(
                    _md(f"🕒 {when}  \n👤 {who} · {s.section}분반 · 학수번호 {c.course_code}")
                )
            if card.reason:
                st.write(_md(card.reason))
            st.caption("✔ " + _md(" · ".join(c.reasons)))
            for caution in c.cautions:
                st.caption(f"⚠️ {_md(caution)}")


def retake_table(items: list[RetakeCandidate]) -> None:
    offered = {True: "개설", False: "동일과목 확인 필요", None: "-"}
    rows = [
        {
            "과목명": r.course_name,
            "이수 학기": r.term,
            "등급": r.grade,
            "학점": num(r.credits),
            "다음 학기": offered[r.offered],
        }
        for r in items
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def citations(items: list[Citation], handbook_label: str) -> None:
    with st.expander(f"📖 근거 보기 ({len(items)}건)", expanded=True):
        for c in items:
            pages = f"{c.page_start}쪽" + (
                f"\\~{c.page_end}쪽" if c.page_end > c.page_start else ""
            )
            st.markdown(f"**{handbook_label} {pages}**")
            if c.section_path:
                st.caption(_md(c.section_path))
            st.markdown("> " + _md(c.quote).replace("\n", "\n> "))
