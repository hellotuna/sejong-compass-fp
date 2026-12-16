"""LangGraph Agent: 도구 선택 → 도구 실행 → 답변 → 검증.

    START → select → tools → answer → END
               ↑                │
               └── 근거 부족 ────┘  (검색어를 바꿔 한 번만 더)

LLM은 select(도구·검색어 고르기)와 answer(설명 쓰기)에서만 부른다. 보통 질문당 2회다.
모델이 계속 실패하면 AgentError를 내고, 부른 쪽이 단일 호출 방식(orchestrator)으로 넘어간다.
"""

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, TypedDict, TypeVar

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode
from langsmith import tracing_context
from pydantic import SecretStr

from core.agent import orchestrator as orc
from core.agent.llm import TIMEOUT_MS, AnswerModel, LlmError, load_prompt
from core.agent.tools import TOOL_LABELS, Toolbox
from core.models import StudentProfile

log = logging.getLogger(__name__)

SELECTOR_VERSION = "selector.v3"
SELECTOR_PATH = Path(__file__).parent / "prompts" / f"{SELECTOR_VERSION}.md"
MAX_ROUNDS = 2  # 도구 선택 횟수 상한
MAX_TOOL_CALLS = 4  # 한 번에 실행하는 도구 수 상한

T = TypeVar("T")


class AgentError(RuntimeError):
    def __init__(self, failures: list[str]):
        super().__init__("Agent 실패")
        self.failures = failures


class ToolSelector(Protocol):
    def select(
        self, model: str, system: str, prompt: str, tools: Sequence[BaseTool]
    ) -> AIMessage: ...


class GeminiToolSelector:
    """LangChain Gemini 모델에 도구를 묶어 부른다."""

    def __init__(self, api_key: SecretStr):
        if not api_key.get_secret_value():
            raise ValueError("GEMINI_API_KEY 설정이 없다 (.streamlit/secrets.toml)")
        self._key = api_key

    def select(self, model: str, system: str, prompt: str, tools: Sequence[BaseTool]) -> AIMessage:
        from langchain_google_genai import ChatGoogleGenerativeAI

        chat = ChatGoogleGenerativeAI(
            model=model,
            api_key=self._key,
            timeout=TIMEOUT_MS / 1000,
            max_retries=1,  # 재시도 순서는 ModelRunner가 정한다
            thinking_level="low",
        )
        try:
            return chat.bind_tools(tools).invoke([SystemMessage(system), HumanMessage(prompt)])
        except Exception as e:  # 원본 메시지에 요청 정보가 섞일 수 있어 종류만 남긴다
            raise LlmError(
                f"도구 선택 오류 {getattr(e, 'code', None) or type(e).__name__}"
            ) from None


class ModelRunner:
    """모델을 순서대로 시도한다. 실패한 시도는 이 질문에서 다시 쓰지 않는다."""

    def __init__(self, models: Sequence[str]):
        self._queue = list(models)
        self._failed: list[str] = []
        self.failures: list[str] = []
        self.last = ""

    def run(self, call: Callable[[str], T]) -> T:
        while self._queue:
            model = self._queue[0]
            if model in self._failed:
                time.sleep(orc.RETRY_WAIT_SEC * self._failed.count(model))
            try:
                result = call(model)
            except (LlmError, orc.InvalidAnswer) as e:
                log.warning("Agent 호출 실패(%s): %s", model, e)
                self.failures.append(f"{model}: {e}")
                self._failed.append(self._queue.pop(0))
                continue
            self.last = model
            return result
        raise AgentError(self.failures)


class AgentState(TypedDict, total=False):
    messages: list[Any]  # 마지막 도구 선택 메시지 또는 도구 결과
    rounds: int
    used: list[str]  # 부른 도구 이름
    queries: list[str]  # 규정 검색어
    result: orc.Answer


def build_graph(
    toolbox: Toolbox,
    runner: ModelRunner,
    selector: ToolSelector,
    llm: AnswerModel,
    *,
    question: str,
    profile: StudentProfile,
    dept_name: str,
    display_term: str,
    history: Sequence[orc.Turn],
):
    tools = toolbox.as_tools()
    selector_system = SELECTOR_PATH.read_text(encoding="utf-8")
    answer_system = load_prompt()

    def select(state: AgentState) -> AgentState:
        parts = [orc.student_section(profile, dept_name, display_term)]
        if history:
            parts.append(orc.history_section(history))
        if state.get("queries"):
            parts.append("[이전 검색]\n" + "\n".join(state["queries"]))
        parts.append(f"[학생 질문]\n{question}")
        prompt = "\n\n".join(parts)
        msg = runner.run(lambda m: selector.select(m, selector_system, prompt, tools))
        calls = [c for c in msg.tool_calls if c["name"] in TOOL_LABELS][:MAX_TOOL_CALLS]
        return {
            "messages": [AIMessage(content="", tool_calls=calls)],
            "rounds": state.get("rounds", 0) + 1,
            "used": state.get("used", []) + [c["name"] for c in calls],
            "queries": state.get("queries", [])
            + [str(c["args"].get("query")) for c in calls if c["name"] == "search_regulations"],
        }

    def answer(state: AgentState) -> AgentState:
        prompt = orc.build_prompt(
            question,
            profile,
            toolbox.progress,
            toolbox.candidates,
            toolbox.hits,
            history,
            dept_name=dept_name,
            display_term=display_term,
            credit_limit=toolbox.credit_limit,
            retakes=toolbox.retakes,
        )

        def call(model: str) -> orc.Answer:
            raw = llm.generate(model, answer_system, prompt)
            return orc.validate(
                raw, prompt, toolbox.candidates, toolbox.hits, toolbox.credit_limit, toolbox.retakes
            )

        return {"result": runner.run(call)}

    def after_select(state: AgentState) -> str:
        if state["messages"][-1].tool_calls:
            return "tools"
        return END if "result" in state else "answer"  # 다시 고를 도구가 없으면 있던 답변을 쓴다

    def after_answer(state: AgentState) -> str:
        retry = state["result"].missing_evidence and state["rounds"] < MAX_ROUNDS
        return "select" if retry else END

    graph = StateGraph(AgentState)
    graph.add_node("select", select)
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=True))
    graph.add_node("answer", answer)
    graph.add_edge(START, "select")
    graph.add_conditional_edges("select", after_select, ["tools", "answer", END])
    graph.add_edge("tools", "answer")
    graph.add_conditional_edges("answer", after_answer, ["select", END])
    return graph.compile()


def run_agent(
    question: str,
    *,
    toolbox: Toolbox,
    selector: ToolSelector,
    llm: AnswerModel,
    models: Sequence[str],
    profile: StudentProfile,
    dept_name: str,
    display_term: str,
    history: Sequence[orc.Turn] = (),
    on_step: Callable[[str], None] | None = None,
) -> orc.Answer:
    """`on_step`은 진행 문구를 받는다(부른 쪽 스레드에서 호출)."""
    runner = ModelRunner(models)
    graph = build_graph(
        toolbox,
        runner,
        selector,
        llm,
        question=question,
        profile=profile,
        dept_name=dept_name,
        display_term=display_term,
        history=history,
    )
    result: orc.Answer | None = None
    used: list[str] = []
    # 환경변수로 LangSmith 추적이 켜져 있어도 학생 정보를 외부로 보내지 않는다
    with tracing_context(enabled=False):
        for update in graph.stream({}, stream_mode="updates"):
            for node, change in update.items():
                if node == "select":
                    used = change["used"]
                    if on_step:
                        for c in change["messages"][-1].tool_calls:
                            on_step(step_text(c))
                elif node == "answer":
                    result = change["result"]
                    if on_step:
                        on_step("✍️ 답변 작성·근거 검증")
    return result.model_copy(
        update={
            "model": runner.last,
            "failures": runner.failures + toolbox.failures,
            "tools": [TOOL_LABELS[n] for n in dict.fromkeys(used)],
        }
    )


def step_text(call: dict[str, Any]) -> str:
    detail = " · ".join(str(v) for v in call["args"].values() if v)
    return f"🔧 {TOOL_LABELS[call['name']]}" + (f": {detail}" if detail else "")
