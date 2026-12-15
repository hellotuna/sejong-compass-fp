"""답변 흐름과 근거 검증 (LLM·임베딩·DB는 가짜)."""

import pytest

from core.agent import orchestrator
from core.agent.llm import Intent, LlmAnswer, LlmError
from core.agent.orchestrator import TEMPLATE, answer_question, guess_intent, unknown_numbers
from core.progress import analyze
from core.recommend import build_candidates
from tests.test_progress import profile, transcript
from tests.test_recommend import NAMES, OFFERINGS, elective_rule
from tests.xlsx_factory import make_row

CHUNK = "나. 재수강한 과목의 성적은\nA0를 초과할 수 없다(학점교류는 제외)."


class FakeEmbedder:
    model, dim = "fake", 3

    def __init__(self, error=None):
        self.calls, self.error = 0, error

    def embed_query(self, text):
        self.calls += 1
        if self.error:
            raise self.error
        return [1.0, 0.0, 0.0]


class FakeIndex:
    def match_handbook_chunks(self, embedding, **kw):
        return [
            {"id": "H:p33:c1", "page_start": 33, "page_end": 33, "section_path": "재수강",
             "kind": "TEXT", "content": CHUNK, "similarity": 0.8}
        ]  # fmt: skip

    def match_courses(self, embedding, *, embed_model, k, restrict_to=None):
        return [{"course_code": c, "similarity": 0.5} for c in restrict_to]


class FakeLlm:
    def __init__(self, *results):
        self.results, self.models, self.prompts = list(results), [], []

    def generate(self, model, system, prompt):
        self.models.append(model)
        self.prompts.append(prompt)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def raw(intent, answer="답변입니다.", recs=(), cites=()):
    return LlmAnswer.model_validate(
        {
            "intent": intent,
            "answer": answer,
            "recommendations": [{"course_code": c, "reason": "이유"} for c in recs],
            "citations": [{"chunk_id": i, "quote": q} for i, q in cites],
        }
    )


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(orchestrator, "RETRY_WAIT_SEC", 0)


def ask(question, llm, embedder=None):
    r, p = elective_rule(), profile()
    t = transcript(make_row(1, code="000099", name="이수한과목", grade="C0"))
    prog = analyze(r, p, t)
    return answer_question(
        question,
        profile=p,
        progress=prog,
        candidates=build_candidates(r, p, t, prog, OFFERINGS, NAMES, {}),
        index=FakeIndex(),
        embedder=embedder or FakeEmbedder(),
        llm=llm,
        models=("main", "backup"),
        handbook_id="H",
        dept_name="테스트학과",
        display_term="2027-1",
    )


def test_추천은_후보_안의_과목만_카드로_만든다():
    emb = FakeEmbedder()
    llm = FakeLlm(raw("RECOMMEND", recs=["000020", "999999"]))
    a = ask("뭐 들을까?", llm, emb)
    assert [c.candidate.course_code for c in a.cards] == ["000020"]
    assert a.model == "main"
    assert emb.calls == 1  # 질문 하나에 임베딩 한 건


def test_프롬프트에_성적_원본이_없다():
    llm = FakeLlm(raw("PROGRESS"))
    ask("졸업까지 뭐가 남았어?", llm)
    assert "이수한과목" not in llm.prompts[0] and "C0" not in llm.prompts[0]


def test_인용은_공백_차이만_허용한다():
    ok = raw(
        "REGULATION",
        "A0를 넘을 수 없습니다.",
        cites=[("H:p33:c1", "재수강한 과목의 성적은 A0를 초과할 수 없다")],
    )
    a = ask("재수강 상한?", FakeLlm(ok))
    assert a.citations[0].page_start == 33


def test_지어낸_인용이면_다음_모델로_넘어가고_끝내_실패하면_템플릿():
    bad = raw("REGULATION", cites=[("H:p33:c1", "재수강은 몇 번이든 할 수 있다고 한다")])
    llm = FakeLlm(bad, LlmError("한도 초과"))
    a = ask("재수강 상한?", llm)
    assert llm.models == ["main", "backup"]
    assert a.model == TEMPLATE
    assert a.citations[0].quote == CHUNK
    assert len(a.failures) == 2


def test_근거_없는_규정_답변은_내보내지_않는다():
    a = ask("재수강 상한?", FakeLlm(raw("REGULATION", "아마 괜찮을 겁니다.")))
    assert a.text == orchestrator.NO_EVIDENCE


def test_자료에_없는_숫자가_있으면_쓰지_않는다():
    llm = FakeLlm(raw("PROGRESS", "777학점 남았습니다."), raw("PROGRESS", "127학점 남았습니다."))
    a = ask("졸업까지 뭐가 남았어?", llm)
    assert a.model == "backup" and "127" in a.text
    assert unknown_numbers("3학점", "3.0학점") == set()


def test_검색과_LLM이_모두_안_돼도_추천은_나온다():
    a = ask("다음 학기 추천해줘", None, FakeEmbedder(error=RuntimeError("x")))
    assert a.model == TEMPLATE and a.cards


def test_키워드_분류():
    assert guess_intent("다음 학기 뭐 들을까?") is Intent.RECOMMEND
    assert guess_intent("남은 학점 알려줘") is Intent.PROGRESS
    assert guess_intent("재수강 상한 있어?") is Intent.REGULATION
