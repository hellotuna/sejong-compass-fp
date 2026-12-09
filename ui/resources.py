"""설정·DB 접근을 Streamlit 캐시로 감싼다 (core는 streamlit을 import하지 않으므로 여기서).

주의: st.cache_data/cache_resource는 모든 세션이 공유한다. 학생 개인 데이터(성적·프로필)는
절대 이 캐시에 넣지 않고 st.session_state에만 둔다.
"""

import streamlit as st

from core.config import Settings, load_settings
from core.models import SupportScope
from core.repo import Department, Repo, create_repo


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
def support_scope() -> SupportScope:
    """지원 학과·입학년도. 졸업요건 규칙(fp_graduation_rules) 적재(M1-3) 전에는 비어 있다."""
    return SupportScope()
