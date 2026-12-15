"""설정·DB 접근을 Streamlit 캐시로 감싼다 (core는 streamlit을 import하지 않으므로 여기서).

주의: st.cache_data/cache_resource는 모든 세션이 공유한다. 학생 개인 데이터(성적·프로필)는
절대 이 캐시에 넣지 않고 st.session_state에만 둔다.
"""

import logging

import streamlit as st

from core.agent.graph import GeminiToolSelector
from core.agent.llm import GeminiAnswerModel, create_answer_model
from core.config import Settings, load_settings
from core.embedding import GeminiEmbedder, create_gemini_embedder
from core.models import SupportScope
from core.recommend import OFFERING_COLUMNS
from core.repo import Department, Repo, create_repo
from core.rules import GraduationRule, scope_from_rows

log = logging.getLogger(__name__)


def _read_secrets() -> dict:
    try:
        return st.secrets.to_dict()
    except FileNotFoundError:
        return {}  # secrets.toml이 없으면 환경변수만 사용


@st.cache_resource
def get_settings() -> Settings:
    return load_settings(_read_secrets())


@st.cache_resource
def get_repo() -> Repo:
    s = get_settings()
    return create_repo(s.SUPABASE_URL, s.SUPABASE_SECRET_KEY.get_secret_value())


@st.cache_data(ttl=3600, show_spinner=False)
def offering_count(term: str) -> int:
    return get_repo().count_offerings(term)


@st.cache_data(ttl=3600, show_spinner=False)
def departments() -> list[Department]:
    return get_repo().list_departments()


@st.cache_data(ttl=3600, show_spinner=False)
def _rule_scope_rows() -> list[dict]:
    return get_repo().list_rule_scope()


def support_scope() -> SupportScope:
    """지원 학과·입학년도·수업연한 = 적재된 졸업요건 규칙(fp_graduation_rules). 조회 실패 시 빈 범위."""
    try:
        return scope_from_rows(_rule_scope_rows())
    except Exception as e:  # 테이블 미적용·네트워크 — 화면에서 모든 학과가 '준비 중'으로 보인다
        log.warning("졸업요건 규칙 조회 실패: %s", type(e).__name__)
        return SupportScope()


@st.cache_data(ttl=3600, show_spinner=False)
def _rule_row(dept_code: str, admission_year: int) -> dict | None:
    return get_repo().get_rule(dept_code, admission_year)


def graduation_rule(dept_code: str, admission_year: int) -> GraduationRule | None:
    row = _rule_row(dept_code, admission_year)
    return GraduationRule.model_validate(row) if row else None


@st.cache_data(ttl=3600, show_spinner=False)
def offering_data(
    term: str,
) -> tuple[list[dict], dict[str, str], dict[str, list[str]], dict[str, str]]:
    """(개설강좌, 과목명, 선수과목, 교과목 개요). 뒤 셋은 학수번호가 키. 공개 학사 데이터라 공유 캐시에 둔다."""
    repo = get_repo()
    offerings = repo.list_offerings(term, OFFERING_COLUMNS)
    prereqs = repo.list_prerequisites()
    codes = {o["course_code"] for o in offerings} | {p for ps in prereqs.values() for p in ps}
    courses = repo.list_courses(codes, ("course_code", "name", "overview"))
    names = {c["course_code"]: c["name"] for c in courses}
    overviews = {c["course_code"]: c["overview"] or "" for c in courses}
    return offerings, names, prereqs, overviews


@st.cache_resource
def get_embedder() -> GeminiEmbedder | None:
    s = get_settings()
    if not s.has_gemini:
        return None
    return create_gemini_embedder(s.GEMINI_API_KEY, s.EMBEDDING_MODEL, s.EMBEDDING_DIM, attempts=2)


@st.cache_resource
def get_answer_model() -> GeminiAnswerModel | None:
    s = get_settings()
    return create_answer_model(s.GEMINI_API_KEY) if s.has_gemini else None


@st.cache_resource
def get_tool_selector() -> GeminiToolSelector | None:
    s = get_settings()
    return GeminiToolSelector(s.GEMINI_API_KEY) if s.has_gemini else None
