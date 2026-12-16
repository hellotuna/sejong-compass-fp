"""확정된 학사 정보로 학업현황·추천 후보를 만든다. 개인 데이터라 공유 캐시에 넣지 않는다."""

import logging

import streamlit as st

from core.models import ParseResult, StudentProfile
from core.progress import Progress, analyze, check_retake_offerings
from core.recommend import Candidate, build_candidates
from core.rules import GraduationRule
from ui import resources, state

log = logging.getLogger(__name__)


def load_progress() -> tuple[StudentProfile, ParseResult, GraduationRule, Progress]:
    """조회에 실패하면 안내를 보여 주고 화면을 멈춘다."""
    profile, transcript = state.confirmed_profile(), state.confirmed_transcript()
    try:
        rule = resources.graduation_rule(profile.dept_code, profile.admission_year)
    except Exception as e:
        log.warning("졸업요건 조회 실패: %s", type(e).__name__)
        st.error(
            "졸업요건을 불러오지 못했습니다. 네트워크를 확인하고 새로고침 없이 다시 열어 주세요."
        )
        st.stop()
    if rule is None:
        st.error("이 학과·입학년도의 졸업요건이 아직 준비되지 않았습니다.")
        st.stop()
    return profile, transcript, rule, analyze(rule, profile, transcript)


def load_candidates(
    profile: StudentProfile, transcript: ParseResult, rule: GraduationRule, progress: Progress
) -> tuple[list[Candidate], Progress]:
    """추천 후보와, 재수강 후보의 개설 여부를 채운 학업현황."""
    term = resources.get_settings().PLANNING_DATA_TERM
    try:
        offerings, names, prereqs, overviews = resources.offering_data(term)
    except Exception as e:
        log.warning("개설강좌 조회 실패: %s", type(e).__name__)
        st.error("개설강좌를 불러오지 못했습니다. 잠시 후 다시 시도하세요.")
        st.stop()
    cands = build_candidates(
        rule, profile, transcript, progress, offerings, names, prereqs, overviews
    )
    codes = {o["course_code"] for o in offerings}
    offered_names = [names[c] for c in codes if c in names]
    return cands, check_retake_offerings(progress, codes, offered_names)
