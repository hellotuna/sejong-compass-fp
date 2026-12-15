"""Streamlit 화면 테스트 (AppTest). 설정·DB 조회는 가짜로 바꿔 끼워 secrets·네트워크를 쓰지 않는다."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.config import load_settings
from core.models import ParseResult, StudentProfile, StudentType, SupportScope
from core.repo import Department
from core.transcript import parse
from tests.test_recommend import NAMES, OFFERINGS, elective_rule
from tests.xlsx_factory import make_row, make_xlsx
from ui import resources

APP = str(Path(__file__).resolve().parents[1] / "app.py")
DEPTS = [
    Department(code="3516", name="인공지능데이터사이언스학과"),
    Department(code="1000", name="국어국문학과"),
]


@pytest.fixture(autouse=True)
def fake_resources(monkeypatch, clean_env, base_secrets):
    settings = load_settings({**base_secrets, "SUPABASE_SECRET_KEY": ""})
    monkeypatch.setattr(resources, "get_settings", lambda: settings)
    monkeypatch.setattr(resources, "departments", lambda: DEPTS)
    monkeypatch.setattr(
        resources, "support_scope", lambda: SupportScope(years_by_dept={"3516": [2025, 2026]})
    )
    rule = elective_rule()
    monkeypatch.setattr(resources, "graduation_rule", lambda dept, year: rule)
    monkeypatch.setattr(resources, "offering_data", lambda term: (OFFERINGS, NAMES, {}, {}))
    monkeypatch.setattr(resources, "get_repo", lambda: None)
    monkeypatch.setattr(resources, "get_embedder", lambda: None)  # Gemini를 부르지 않는다
    monkeypatch.setattr(resources, "get_answer_model", lambda: None)
    monkeypatch.setattr(resources, "get_tool_selector", lambda: None)


def run(page: str | None = None, **session) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    for k, v in session.items():
        at.session_state[k] = v
    at.run()
    if page:
        at.switch_page(page).run()
    return at


def confirmed_state() -> dict:
    profile = StudentProfile(
        student_type=StudentType.DOMESTIC_REGULAR,
        dept_code="3516",
        admission_year=2025,
        next_term_grade=2,
    )
    transcript: ParseResult = parse(make_xlsx([make_row(1)]))
    return {"profile": profile, "transcript": transcript}


@pytest.mark.parametrize("page", ["pages/progress.py", "pages/chat.py"])
def test_확정_전에는_분석_화면을_막는다(page):
    at = run(page)
    assert not at.exception
    assert any("먼저 **정보 입력**" in i.value for i in at.info)


@pytest.mark.parametrize("page", ["pages/progress.py", "pages/chat.py"])
def test_확정_후에는_분석_화면을_연다(page):
    at = run(page, **confirmed_state())
    assert not at.exception
    assert not any("먼저 **정보 입력**" in i.value for i in at.info)


def test_입력_화면_첫_진입():
    at = run()
    assert not at.exception
    assert at.title[0].value == "📝 정보 입력"
    assert any("주전공 학과와 입학년도" in e.value for e in at.error)
    assert any("동의" in w.value for w in at.warning)


def test_외국인_유학생은_지원하지_않는다():
    at = run()
    at.radio[0].set_value(StudentType.INTERNATIONAL).run()
    assert any("국내 정규 학생만" in e.value for e in at.error)


def test_준비_중_학과는_확정할_수_없다():
    at = run()
    at.selectbox[0].set_value("1000").run()
    at.selectbox[1].set_value(2025).run()
    assert any("준비 중" in e.value for e in at.error)
    assert at.button[0].disabled or any(b.label == "확정" and b.disabled for b in at.button)


def test_확정된_정보는_요약으로_보이고_사이드바에도_표시():
    at = run(**confirmed_state())
    assert any("확정된 정보" in s.value for s in at.success)
    assert any("인공지능데이터사이언스학과" in m.value for m in at.sidebar.markdown)


def test_내_정보_지우기():
    at = run(**confirmed_state())
    next(b for b in at.sidebar.button if b.label == "내 정보 지우기").click().run()
    assert "profile" not in at.session_state


def test_수정_후_다시_확정하면_프로필이_바뀐다():
    at = run(**confirmed_state(), editing=True)
    assert any("기존에 확정한 성적표" in i.value for i in at.info)
    year = next(s for s in at.selectbox if s.label.startswith("입학년도"))
    year.set_value(2026).run()
    next(b for b in at.button if b.label == "확정").click().run()
    assert not at.exception
    assert at.session_state["profile"].admission_year == 2026
    assert any("확정된 정보" in s.value for s in at.success)


def test_학업현황은_남은_학점과_미이수_필수를_보여_준다():
    at = run("pages/progress.py", **confirmed_state())
    assert {m.label: m.value for m in at.metric}["남은 학점"] == "127"
    assert any("균형교양" in m.value for m in at.markdown)


def test_상담은_예시_질문으로_추천_카드를_보여_주고_기록을_남긴다():
    at = run("pages/chat.py", **confirmed_state())
    next(b for b in at.button if b.label.startswith("AI 쪽에")).click().run()
    assert not at.exception
    assert any("전선A" in m.value for m in at.markdown)
    assert len(at.session_state["messages"]) == 1


def test_질문_한도를_넘으면_입력을_막는다():
    at = run("pages/chat.py", **confirmed_state(), question_count=30)
    assert at.chat_input[0].disabled
    assert any("모두 썼습니다" in w.value for w in at.warning)


def test_AI_설명이_빠진_답변은_다시_받아_바꾼다():
    at = run("pages/chat.py", **confirmed_state())
    next(b for b in at.button if b.label.startswith("AI 쪽에")).click().run()
    next(b for b in at.button if b.label == "AI 설명 다시 받기").click().run()
    assert not at.exception
    assert len(at.session_state["messages"]) == 1
    assert at.session_state["question_count"] == 2
