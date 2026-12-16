"""LangGraph Agent 흐름 (LLM·임베딩·DB는 가짜)."""

import pytest
from langchain_core.messages import AIMessage

from core.agent import orchestrator
from core.agent.llm import LlmError
from core.agent.orchestrator import TEMPLATE, answer_question
from core.progress import analyze
from core.recommend import build_candidates
from tests.test_agent import CHUNK, FakeEmbedder, FakeIndex, FakeLlm, raw
from tests.test_progress import profile, transcript
from tests.test_recommend import NAMES, OFFERINGS, elective_rule
from tests.xlsx_factory import make_row

GOOD_CITE = [("H:p33:c1", "재수강한 과목의 성적은 A0를 초과할 수 없다")]


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(orchestrator, "RETRY_WAIT_SEC", 0)


class FakeSelector:
    """미리 정한 도구 호출을 차례로 돌려준다."""

    def __init__(self, *rounds):
        self.rounds, self.models, self.prompts = list(rounds), [], []

    def select(self, model, system, prompt, tools):
        self.models.append(model)
        self.prompts.append(prompt)
        r = self.rounds.pop(0)
        if isinstance(r, Exception):
            raise r
        calls = [{"name": n, "args": a, "id": f"c{i}"} for i, (n, a) in enumerate(r)]
        return AIMessage(content="", tool_calls=calls)


def ask(question, selector, llm, models=("main", "backup"), steps=None):
    r, p = elective_rule(), profile()
    t = transcript(make_row(1, code="000099", name="이수한과목", grade="C0"))
    prog = analyze(r, p, t)
    return answer_question(
        question,
        selector=selector,
        on_step=steps.append if steps is not None else None,
        profile=p,
        progress=prog,
        candidates=build_candidates(r, p, t, prog, OFFERINGS, NAMES, {}),
        index=FakeIndex(),
        embedder=FakeEmbedder(),
        llm=llm,
        models=models,
        handbook_id="H",
        dept_name="테스트학과",
        display_term="2027-1",
    )


def test_고른_도구의_결과만_답변_모델에_넘긴다():
    llm = FakeLlm(raw("REGULATION", "A0까지입니다.", cites=GOOD_CITE))
    steps = []
    a = ask(
        "재수강 상한?",
        FakeSelector([("search_regulations", {"query": "재수강 성적"})]),
        llm,
        steps=steps,
    )
    assert a.citations[0].page_start == 33
    assert a.tools == ["학사규정 검색"]
    assert "전선A" not in llm.prompts[0] and CHUNK in llm.prompts[0]
    assert "재수강 성적" in steps[0]


def test_복합_질문은_도구를_여러_개_쓴다():
    sel = FakeSelector(
        [
            ("recommend_courses", {"interest": "AI", "category": "전공선택"}),
            ("search_regulations", {"query": "재수강"}),
        ]
    )
    a = ask("추천이랑 규정", sel, FakeLlm(raw("MIXED", recs=["000020"], cites=GOOD_CITE)))
    assert [c.candidate.course_code for c in a.cards] == ["000020"]
    assert a.citations
    assert a.tools == ["과목 추천 계산", "학사규정 검색"]


def test_이수구분을_지정하면_그_구분만_후보가_된다():
    llm = FakeLlm(raw("RECOMMEND", recs=["000020"]))
    ask("전선만", FakeSelector([("recommend_courses", {"category": "전공선택"})]), llm)
    assert "전선A" in llm.prompts[0] and "가짜필수" not in llm.prompts[0]


def test_근거가_없으면_검색어를_바꿔_한_번_더_찾는다():
    sel = FakeSelector(
        [("search_regulations", {"query": "첫 검색"})],
        [("search_regulations", {"query": "둘째 검색"})],
    )
    a = ask("상한?", sel, FakeLlm(raw("REGULATION"), raw("REGULATION", cites=GOOD_CITE)))
    assert "첫 검색" in sel.prompts[1]
    assert a.citations and not a.missing_evidence


def test_두_번_찾아도_없으면_모른다고_답하고_멈춘다():
    q = [("search_regulations", {"query": "x"})]
    a = ask("상한?", FakeSelector(q, q), FakeLlm(raw("REGULATION"), raw("REGULATION")))
    assert a.text == orchestrator.NO_EVIDENCE


def test_모델이_실패하면_보조_모델로_이어_간다():
    sel = FakeSelector(LlmError("과부하"), [("get_progress", {})])
    a = ask("남은 학점?", sel, FakeLlm(raw("PROGRESS", "127학점 남았습니다.")))
    assert sel.models == ["main", "backup"]
    assert a.model == "backup" and "main" in a.failures[0]


def test_도구_선택이_모두_실패하면_단일_호출로_답한다():
    sel = FakeSelector(LlmError("과부하"), LlmError("과부하"))
    a = ask("추천해줘", sel, FakeLlm(raw("RECOMMEND", recs=["000020"])))
    assert a.cards and a.tools == [] and a.model == "backup"


def test_LLM이_끝내_안_되면_템플릿():
    err = LlmError("과부하")
    a = ask("추천해줘", FakeSelector(err, err), FakeLlm(err, err, err))
    assert a.model == TEMPLATE and a.cards


def test_잘못된_도구_인자는_답변을_멈추지_않는다():
    sel = FakeSelector([("recommend_courses", {"category": "없는구분"})])
    a = ask("안녕", sel, FakeLlm(raw("OTHER", "수강 상담을 도와드립니다.")))
    assert a.text.startswith("수강 상담")


def test_성적_원본은_어느_모델에도_보내지_않는다():
    sel = FakeSelector([("get_progress", {})])
    llm = FakeLlm(raw("PROGRESS"))
    ask("남은 학점?", sel, llm)
    for prompt in sel.prompts + llm.prompts:
        assert "이수한과목" not in prompt and "C0" not in prompt


def test_규정을_찾지_않은_MIXED는_추천으로_본다():
    sel = FakeSelector([("get_progress", {}), ("recommend_courses", {})])
    a = ask("남은 거랑 추천", sel, FakeLlm(raw("MIXED", recs=["000020"])))
    assert a.text == "답변입니다." and a.cards and not a.missing_evidence
