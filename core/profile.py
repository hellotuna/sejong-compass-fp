"""학생 프로필 검증 (decisions 2026-12-09 "M1 범위")."""

from core.models import AdmissionType, StudentProfile, StudentType, SupportScope

TRANSFER_NOTICE = (
    "편입생은 편입 시 소속 학과(부)장이 정해준 과목이수지정표에 따라 이수합니다(수강편람 p6). "
    "졸업요건 분석은 참고용으로만 보세요."
)


def eligibility_errors(profile: StudentProfile, scope: SupportScope) -> list[str]:
    """서비스를 쓸 수 없는 사유. 비어 있으면 이용 가능."""
    errors = []
    if profile.student_type is not StudentType.DOMESTIC_REGULAR:
        errors.append("국내 정규 학생만 지원합니다. 외국인 유학생·교환학생은 지원 대상이 아닙니다.")
    if not scope.supports(profile.dept_code, profile.admission_year):
        years = scope.years_by_dept.get(profile.dept_code)
        if years:
            errors.append(
                f"{profile.admission_year}학년도 입학자는 지원하지 않습니다 "
                f"(지원 입학년도: {min(years)}~{max(years)})."
            )
        else:
            errors.append("선택한 학과는 아직 지원하지 않습니다(준비 중).")
    return errors


def profile_notices(profile: StudentProfile) -> list[str]:
    """이용은 가능하지만 함께 보여 줄 안내."""
    notices = []
    if profile.admission_type is AdmissionType.TRANSFER:
        notices.append(TRANSFER_NOTICE)
    if profile.teacher_training:
        notices.append(
            "교직과정 이수 요건은 졸업요건 분석에 포함하지 않습니다(수강편람 '교직과정 이수 안내' 참고)."
        )
    return notices
