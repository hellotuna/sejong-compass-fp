"""설정·DB 접근을 Streamlit 캐시로 감싼다 (core는 streamlit을 import하지 않으므로 여기서).

주의: st.cache_data/cache_resource는 모든 세션이 공유한다. 학생 개인 데이터(성적·프로필)는
절대 이 캐시에 넣지 않고 st.session_state에만 둔다.
"""

import logging

import streamlit as st

from core.config import Settings, load_settings
from core.models import SupportScope
from core.repo import Department, Repo, create_repo
from core.rules import scope_from_rows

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
