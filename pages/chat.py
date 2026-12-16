"""③ AI 상담: 다음 학기 추천과 학사규정 질의응답."""

import streamlit as st

from core.agent.orchestrator import (
    MAX_QUESTION_CHARS,
    TEMPLATE,
    Answer,
    Turn,
    answer_question,
)
from core.handbook import handbook_id_for
from core.progress import num
from ui import cards, resources, state
from ui.analysis import load_candidates, load_progress
from ui.gate import require_confirmed

EXAMPLES = (
    "AI 쪽에 관심 있는데 다음 학기 뭐 들을까?",
    "재수강하면 성적 상한이 있어?",
    "AI 과목 추천해 주고, 한 학기에 몇 학점까지 되는지도 알려줘",
    "졸업까지 뭐가 남았어?",
)
HISTORY_TURNS = 2

st.title("💬 AI 상담")
require_confirmed()
settings = resources.get_settings()
profile, transcript, rule, progress = load_progress()
messages: list[tuple[str, Answer]] = st.session_state.setdefault(state.MESSAGES, [])
used = st.session_state.setdefault(state.QUESTION_COUNT, 0)
limit = settings.MAX_QUESTIONS_PER_SESSION

st.caption(
    f"{settings.PLANNING_DISPLAY_TERM} 수업 추천과 수강신청·학사규정 질문에 근거와 함께 답합니다. "
    "질문에 이름·학번 등 개인정보를 쓰지 마세요."
)


def show_answer(a: Answer) -> None:
    st.markdown(a.text.replace("~", "\\~"))
    if a.cards:
        cards.course_cards(a.cards)
        total = sum(c.candidate.credits for c in a.cards)
        st.caption(
            f"합계 {num(total)}학점 · 시간이 겹치지 않는 분반으로 골랐습니다. "
            "이미 C+ 이하를 받은 과목의 재수강은 학업현황에서 확인하세요."
        )
    if a.retakes:
        cards.retake_table(a.retakes)
    if a.citations:
        cards.citations(a.citations, settings.HANDBOOK_DISPLAY_LABEL)
    if a.tools:
        st.caption("🔧 Agent가 사용한 도구: " + " → ".join(a.tools))
    st.caption(
        "AI 설명 없이 계산·검색 결과만으로 만든 답변입니다."
        if a.model == TEMPLATE
        else f"답변 생성: {a.model}"
    )


def model_order() -> tuple[str, ...]:
    """이 세션에서 기본 모델이 실패한 적이 있으면 보조 모델부터 부른다(기다리는 시간 절약)."""
    main, backup = settings.LLM_MODEL, settings.LLM_FALLBACK_MODEL
    if any(f.startswith(main) for _, a in messages for f in a.failures):
        return (backup, backup, backup, main)
    return (main, backup, backup, backup)


def ask(question: str, on_step) -> Answer:
    candidates, checked = load_candidates(profile, transcript, rule, progress)
    return answer_question(
        question,
        profile=profile,
        progress=checked,
        candidates=candidates,
        index=resources.get_repo(),
        embedder=resources.get_embedder(),
        llm=resources.get_answer_model(),
        selector=resources.get_tool_selector(),
        on_step=on_step,
        models=model_order(),
        handbook_id=handbook_id_for(settings.PLANNING_DATA_TERM),
        dept_name=rule.dept_name,
        display_term=settings.PLANNING_DISPLAY_TERM,
        history=[Turn(question=q, answer=a.text) for q, a in messages[-HISTORY_TURNS:]],
    )


for q, a in messages:
    st.chat_message("user").write(q)
    with st.chat_message("assistant", avatar="🧭"):
        show_answer(a)

clicked = None
# 과부하로 AI 설명이 빠진 답변은 같은 질문을 다시 보낼 수 있게 한다
can_retry = bool(messages) and messages[-1][1].model == TEMPLATE and used < limit
if can_retry and st.button("AI 설명 다시 받기", icon="🔄"):
    clicked = messages[-1][0]
if not messages:
    st.markdown("**이렇게 물어보세요**")
    cols = st.columns(2)
    for i, text in enumerate(EXAMPLES):
        if cols[i % 2].button(text, width="stretch"):
            clicked = text

if used >= limit:
    st.warning(f"한 번에 물을 수 있는 질문 {limit}개를 모두 썼습니다.")
typed = st.chat_input("질문을 입력하세요", max_chars=MAX_QUESTION_CHARS, disabled=used >= limit)
question = typed or clicked
if question and question.strip() and used < limit:
    st.session_state[state.QUESTION_COUNT] = used + 1
    st.chat_message("user").write(question)
    with (
        st.chat_message("assistant", avatar="🧭"),
        st.status("Agent가 필요한 도구를 고르는 중…", expanded=True) as status,
    ):
        answer = ask(question, status.write)
    if clicked and messages and messages[-1][0] == clicked:
        messages.pop()  # 다시 받은 답변으로 바꾼다
    messages.append((question, answer))
    st.rerun()
