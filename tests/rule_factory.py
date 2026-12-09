"""테스트용 가짜 졸업요건 규칙 (실제 수강편람 값 아님)."""

import copy


def make_rule(**over) -> dict:
    base = {
        "id": "TEST-2026",
        "dept_code": "9999",
        "dept_name": "테스트학과",
        "college": "테스트대학",
        "track": "테스트계열",
        "admission_from": 2026,
        "admission_to": 2026,
        "program_years": 4,
        "total_credits": "130",
        "major_dept_codes": ["9999"],
        "buckets": [
            {
                "key": "MAJOR_REQUIRED",
                "label": "전공필수",
                "min_credits": "24",
                "completion_types": ["전공필수"],
                "required_courses": [
                    {
                        "name": "가짜필수",
                        "course_code": "000001",
                        "credits": "3",
                        "sources": [{"page": 5}],
                    }
                ],
                "sources": [{"page": 3}],
            },
            {
                "key": "BALANCED",
                "label": "균형교양",
                "min_credits": "9",
                "completion_types": ["균형교양필수"],
                "area_choice": {
                    "min_areas": 3,
                    "excluded_areas": ["가"],
                    "areas": {"가": ["a"], "나": ["b"]},
                },
                "sources": [{"url": "https://example.invalid/x", "retrieved": "2026-12-09"}],
            },
        ],
        "second_majors": [
            {
                "kind": "복수전공",
                "primary_min_credits": {"MAJOR_REQUIRED": "15"},
                "sources": [{"page": 4}],
            }
        ],
        "handbook_id": "HANDBOOK-2026-1",
        "rule_version": "1",
        "verified_by": None,
        "sources": [{"page": 3, "note": "학점표"}],
    }
    out = copy.deepcopy(base)
    out.update(over)
    return out
