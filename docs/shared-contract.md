# Compass 기존 테이블 읽기 계약 (v2, 2026-12-09)

> 이 서비스가 Supabase 프로젝트 "Sejong Compass FP"(팀 프로젝트 Compass와 별도) 안의 Compass 구조 테이블 중 **읽기만 하는** 것과 컬럼 목록.
> 원천 정의는 Compass 저장소 `supabase/migrations/0002_academic.sql`. 이 목록 밖의 테이블·컬럼은 쓰지 않는다.
> v1(shared 뷰 + 전용 role 방식)은 폐기했다 — decisions 2026-12-09 "DB 접속: 전용 secret key".

## 1. 원칙
- 아래 테이블은 **SELECT만**. 변경·DDL 금지. 더 필요한 정보가 있으면 `fp_` 새 테이블에 만든다.
- `core/repo.py`의 `READ_TABLES` 상수가 이 문서와 일치해야 한다. 쓰는 컬럼은 `select("col1,col2")`로 명시한다(`*` 금지 — 컬럼이 추가·변경돼도 영향을 줄이기 위함).
- 기존 테이블의 아래 컬럼이 바뀌면 이 서비스가 깨진다. 바뀐 것을 알게 되면 이 문서와 repo를 함께 고친다.
  M0에 `-m db` 테스트로 "아래 컬럼이 모두 조회되는지" 확인하는 계약 테스트를 둔다.
- 개인정보 테이블(`users`, `user_*`, `auth_sessions`, `course_import_previews`, `auth.*`)은 읽지 않는다.

## 2. 읽는 테이블과 컬럼

### `departments`
`code`(개설학과코드), `name`, `college`

### `courses` (학수번호 마스터)
`course_code`(문자열, 0 패딩 유지), `name`, `name_en`, `credits`, `theory_hours`, `lab_hours`,
`overview`(교과목 개요 — 임베딩 원천), `objectives`(최근 수업계획서 교과목표), `latest_term`, `updated_at`

### `course_offerings` (개설강좌, 1행 = 1분반)
`id`, `term`, `course_code`, `dept_code`, `dept_name`, `owner_dept_name`, `section`, `completion_type`(이수구분 원문),
`grade_year`, `credits`, `class_type`, `lecture_type`, `cyber_type`, `language`, `liberal_domain`,
`schedule`(jsonb `[{"day":"MON","start":"16:30","end":"18:30"}]`), `schedule_raw`, `room`, `professor`, `notes`
- 키: (term, course_code, dept_code, section). 분반 번호는 학과마다 따로 매겨진다.
- 조회는 항상 `term = PLANNING_DATA_TERM`(2026-1) 필터.
  예외: 1회성 초안 스크립트 `scripts/draft_major_required.py`는 전공필수 과목 초안을 위해 DB의 다른 학기(2025-W·2026-S·2026-2)도 읽는다(앱 기능은 항상 PLANNING_DATA_TERM).

### `course_prerequisites`
`course_code`, `prereq_code`, `kind`(REQUIRED | RECOMMENDED), `source`
- 수업계획서 선수과목 칸에서 교과목명이 유일하게 매칭된 것만 있다(244건). 없다고 "선수과목 없음"으로 단정하지 않는다.

### `course_syllabi` (키: term, course_code)
`term`, `course_code`, `course_name`, `target_desc`, `prerequisites_raw`, `objectives`, `grading_type`, `grading`, `weekly`

## 3. 데이터 범위 (2026-12-02 Compass 운영 DB 기준)
- 학기 2025-W, 2026-1, 2026-S, 2026-2 · 전체 학과. 행 수(추정) courses 2,060 · course_offerings 6,380 · course_syllabi 2,239.
- 이 서비스는 `2026-1`을 2027-1로 가정해 쓴다. 2026-1 원천 xlsx에 `개설학과코드` 열이 없어 Compass가 학과명으로 매핑했으므로,
  M1에서 2026-1 행의 `dept_code` 누락·이상 여부를 확인한다.
- **2026-12-09 점검 결과** (`scripts/check_offerings.py`, `docs/reports/offerings-check-2026-1.md`):
  2026-1 분반 3,155 · 학수번호 1,101. `dept_code` 누락 0, `departments`에 없는 코드 0, 코드-학과명 불일치 0.
  - 데이터사이언스: `3225` 데이터사이언스학과(구 명칭, 7분반), `3516` 인공지능데이터사이언스학과(41분반),
    `9005` 대양휴머니티칼리지 소속이지만 `owner_dept_name`이 인공지능데이터사이언스학과인 분반 9개.
  - `owner_dept_name` ≠ `dept_name`인 행 207개 → 학과별 개설강좌를 거를 때 `owner_dept_name`도 본다.
  - `completion_type`은 전체 명칭(`전공선택`·`공통교양필수` 등)과 약어(`기필`·`균필`)가 섞여 있다. 성적표는 약어(`전필`·`공필`…)를 쓴다 → 정규화 표 필요.
