# 진행 상황

## 2026-12-16 발표 준비 (브랜치 `feat/presentation`)
### 완료
- 배점표에 맞춘 발표 구성안·질문 목록·샘플 사용자 3명: `docs/presentation.md`, `data/demo/`
- 내레이션 없는 4분 시연 영상 대본(장면·자막·질문): `docs/demo-video.md`
- 질문을 실제 Gemini로 확인하면서 고친 것
  - 남은 학점이 이미 차는 구분의 과목을 더 추천하던 문제
  - "현황+추천" 질문을 규정 질문으로 잘못 분류하면 답변이 "근거 없음"으로 바뀌던 문제
  - F를 받은 과목을 "아직 듣지 않은"으로 표시하던 문구
- `gemini-3.8-flash`의 Agent 동작과 근거 부족 시 재검색을 실제 호출로 확인했다(3.8-flash는 여전히 503이 잦다)
- 최대 신청 학점을 학생 성적으로 계산해 답하는 도구 추가(`core/credit_limit.py`). 실제 Gemini로 세 학생 확인(21·18·18학점), 발표용 캡처 다시 촬영
- "내가 이수한 과목 중 재수강 가능한 수업"에 성적표 기준으로 답하는 도구 추가(`get_retake_courses`). 실제 Gemini로 세 학생, 브라우저로 화면 확인
- 제출용 압축파일 생성 스크립트(`scripts/build_submission.py`)와 제출 안내(`docs/submission.md`) 추가
- 단위 테스트 293개 통과

## 2026-12-16 LangGraph Agent (브랜치 `feat/langgraph-agent`)
### 완료
- `core/agent/graph.py`·`tools.py`: 도구 선택 → 실행 → 답변 → 검증, 근거가 없으면 검색어를 바꿔 재검색, 실패하면 단일 호출로 전환
- 상담 화면: 도구를 고르는 과정을 실시간으로 표시, 답변 아래에 사용한 도구 표시, 복합 질문 예시 버튼 추가
- 단위 테스트 273개 통과. 실제 Gemini로 추천·규정·복합 질문, 브라우저로 복합·규정 질문 확인(`gemini-3.5-flash-lite`)

### 알려진 한계
- `gemini-3.8-flash`는 종일 503이어서 이 모델의 Agent 동작은 확인하지 못했다. 촬영은 `LLM_MODEL=gemini-3.5-flash-lite`로 실행한다(`docs/presentation.md`)
- 재검색 경로는 가짜 모델 테스트로만 확인했다

## 2026-12-16 시연판 완성 (브랜치 `feat/demo`)
### 완료
- 학업현황: `core/progress.py`, `pages/progress.py` — 구분별 학점, 미이수 필수과목, 균형교양 영역, 재수강 후보
- 추천: `core/recommend.py` — 2026-1 실제 개설강좌에서 후보·우선순위·시간이 겹치지 않는 분반을 코드로 계산
- AI 상담: `core/agent/`, `pages/chat.py` — 질문당 임베딩 1건 + LLM 1회(실패 시 재시도), 과목·인용·숫자 검증, 템플릿 폴백
- 시연: 가상 성적표 `data/demo/demo_transcript.xlsx`, 대본 `docs/presentation.md`
- 단위 테스트 263개 통과. 실제 앱에서 입력 → 학업현황 → 추천 → 규정 질문 흐름을 브라우저로 확인

### 알려진 한계
- 확인 당시 `gemini-3.8-flash`가 과부하(503/504)여서 실제 답변은 모두 `gemini-3.5-flash-lite`로 확인했다. 3.8-flash 답변은 확인하지 못했다
- 다전공 학점은 계산하지 않는다(안내만). 답변 품질 정량 평가는 하지 않았다
- 숫자 검증은 자료 어딘가에 있는 값인지만 본다. 맥락이 틀린 숫자는 거르지 못한다

### 사람이 할 일
- 시연 영상 촬영·제출

## 2026-12-16 M1-5 교과목 임베딩 (브랜치 `feat/m1-course-embeddings`)
### 완료
- 평가 질문 22개, `core/course_text.py`, `search_courses`, `fp_0004` 적용, 적재 스크립트
- 2026-1 개설 과목 1,101개 모두 적재(과목명만 쓴 것 27개). DB 검색 평가 Hit@3·Hit@10 95%(기준 80%), Hit@1 77% — `docs/reports/course-embeddings-2026-1.md`
- 단위 테스트 241개, 교과목 DB 테스트 2개 통과

### 알려진 한계 (M4에서 고려)
- "운동"처럼 넓은 말은 무용 과목이 위로 오고 골프·스쿼시가 10위 밖이다(c03)
- 관련 과목이 적은 주제는 2위부터 무관한 과목이 섞인다(예: 해킹 → 약초학). 유사도 하한과 이수구분 필터가 필요하다

### 다음 할 일
- main 병합 → M2 학사규정 질의응답(LLM 모델·무료 한도 확인부터)

## 2026-12-16 M1-4 수강편람 검색 (브랜치 `feat/m1-handbook`)
### 완료
- 수강편람 청킹 405개(`docs/reports/handbook-chunks-2026-1.md`), 임베딩 비교 → `gemini-embedding-2` 1536차원(decisions 2026-12-16)
- `fp_0003` 적용, 수강편람 405개 적재(`scripts/load_handbook.py --apply`), 졸업요건 규칙 8개 적재. 사용자 위임으로 Claude가 실행
- 검색: `core/rag.py` `search_handbook` → `fp_match_handbook_chunks`. 새 객체의 RLS·권한 확인(anon·authenticated 접근 불가)
- `-m "db or live"` 테스트 10개 통과(평가 질문 36개 DB 검색 Hit@5 85% 이상 기준 포함)
- DB가 Compass와 별도 Supabase 프로젝트임을 문서에 반영

### 사람이 할 일
1. 별도 확인 항목 5종(`docs/rules-review.md`) 중 학과 사무실에서 확인할 수 있는 것 알려 주기
2. DB의 개인정보 테이블(`users`, `user_*`, `auth_sessions`)이 실제 사용자 데이터 사본인지 확인하고 필요 없으면 정리
3. 브랜치 검토 후 main 병합

### 다음 할 일
- M1-5 `feat/m1-course-embeddings`: 교과목 개요 임베딩(`fp_0004`, 약 2,000개)
- M2 전: LLM 모델 확정(Gemini 무료 등급), 검색에 입학년도를 반영할지 검토

## 2026-12-10 M1-3 졸업요건 규칙 검수 (브랜치 `feat/m1-rules`)
### 완료
- 2019~2026학년도 규칙 8개 위임 검수(decisions 2026-12-10 "규칙 검수 위임·별도 확인 항목"): `AIDS-2024~2026`(3516), `DS-2019~2023`(3225, 신규).
  판정·근거·별도 확인 항목은 `docs/rules-review.md`
- 규칙 모델: `user_checks`(별도 확인 필요 문장), 버킷 `course_policy`(`all`/`reference`), `certifications_exempt_admission`(편입생 졸업인증 면제)
- 홈페이지 교과과정으로 2026 전공필수 확정(7과목 24학점, 초안의 미확인 6학점 해소), 2025는 안내용 목록(27학점), 2024·3225는 학점으로만 판정
- 졸업인증 안내를 입학년도별 기준(2022 이전 영어·고전독서 모두 / 2023 이후 3개 중 2개)과 편입생 면제로 수정
- 테스트 156개 통과(`db`·`live` 마커 7개 제외), `scripts.load_rules` dry-run 적재 대상 8개

### 사람이 할 일
1. `sql/fp_0002_graduation_rules.sql`을 SQL Editor에서 적용(아직이면) → `sql/README.md`에 적용일 기입
2. `uv run python -m scripts.load_rules --apply`로 규칙 8개 적재 (DB 쓰기 — 사람이 실행)
3. 별도 확인 항목 5종 중 확인할 수 있는 것(특히 2024학년도·3225 전공필수 과목 목록)을 알려 주면 규칙에 반영
4. 브랜치 검토 후 main 병합

### 다음 할 일
- M1-4 `feat/m1-handbook`: 수강편람 청킹(페이지 보존) → D-1 임베딩 비교 → `fp_0003` → 적재

## 2026-12-09 M1 계획 (데이터)
- 자료: `data/raw/2026-1학기 수강편람_20260123.pdf`(147쪽, 입학년도별 교과과정 p34~70 = 2019~2026), 성적표 샘플 `기이수성적조회_*.xlsx`
- 작업 단위 (브랜치 순서)
  1. ~~`feat/m1-offerings-check` — 2026-1 개설강좌 `dept_code` 점검~~ → 완료: 이상 없음. 결과·후속 사항은 shared-contract §3
  2. `feat/m1-profile-transcript` — `StudentProfile`·`TranscriptRow`, 성적 파서, 정보 입력 화면, 입력 전 이용 제한
     → 구현 완료(테스트 114개). 샘플 성적표: 49과목·정규학기 7 → 4학년 제안, `교양` 8과목 경고.
     지원 범위는 졸업요건 규칙(3번) 적재 전까지 비어 있어 확정은 불가, 미리보기는 가능
  3. `feat/m1-rules` — (인공지능)데이터사이언스학과 2026→2019 규칙 JSON(사람 검수), `fp_0002`, 적재
     → 코드 완료(규칙 모델·`fp_0002`·적재 스크립트·지원 범위 연결·수업연한/초과학기/졸업인증 입력).
     → 2026-12-10 규칙 8개(2019~2026) 위임 검수 완료, 별도 확인 항목 5종. 기록 `docs/rules-review.md`
  4. `feat/m1-handbook` — 청킹(페이지 보존) → D-1 임베딩 비교 → `fp_0003` → 적재
  5. `feat/m1-course-embeddings` — 교과목 개요 임베딩
- 범위 결정: decisions 2026-12-09 "M1 범위"

## 2026-12-09 M0 기반 (브랜치 `feat/m0-skeleton`)
### 완료
- uv 프로젝트(Python 3.12): streamlit 1.68.0, supabase 2.34.1, pydantic 2.14.4, pydantic-settings 2.16.4, pandas 3.1.2, openpyxl 3.1.5 / dev: pytest 9.2.0, ruff 0.17.6
- `core/config.py`: Settings — 환경변수 → `st.secrets` 순, 학기 형식 검증, 키는 `SecretStr`
- `core/repo.py`: `READ_TABLES`·`WRITE_TABLES`·계약 컬럼 상수, 개인정보 테이블 차단, `select("*")` 금지, `count_offerings`, `list_departments`
- `app.py` + `pages/` 3개: 사이드바 "다음 학기 개설강좌 N건", 동의 체크박스, 내 정보 지우기, 고지문
- `sql/fp_0001_init.sql` (`fp_schema_migrations`), `sql/README.md` — 2026-12-09 SQL Editor에서 적용 완료
- 테스트: 단위 40개 통과, `-m db` 계약 테스트 7개 통과(2026-12-09, `sb_secret_` 키로 접속 확인) / CI: `.github/workflows/ci.yml`
- 스모크: Streamlit `AppTest`로 secrets 없이 3개 페이지 이동, 잘못된 학기 → 오류 표시 확인

### 사람이 할 일
1. ~~`uv run pytest -m db`~~ → 2026-12-09 통과
2. ~~`uv run streamlit run app.py` 사이드바 건수 확인~~ → 2026-12-09 확인
3. ~~SQL Editor에서 `sql/fp_0001_init.sql` 적용~~ → 2026-12-09 완료
4. (선택) GitHub 저장소 연결 후 push → CI 확인. 배포는 하지 않음(D-6)

### 다음 할 일 (M1)
- D-1 LLM·임베딩 확정, 성적 엑셀 파서, 졸업요건 JSON, 수강편람 청킹·임베딩, 2026-1 `dept_code` 누락 확인

## 2026-12-09 (착수)
### 완료
- 기획서 확정, 설계 문서 작성: CLAUDE.md, architecture.md, shared-contract.md, data-schema.md, agent-spec.md, decisions.md
- 확정: Streamlit 단일 앱 / 로그인 없음(세션 상태) / 2026-1을 2027-1로 가정 / 전용 secret key + 기존 테이블 읽기 전용 + `fp_` 새 테이블

### 미결
- D-1 LLM·임베딩·프레임워크, D-5 서비스 이름 (decisions.md) — D-6은 "배포 안 함"으로 확정

### 다음 할 일
1. Supabase 대시보드에서 이 서비스 전용 secret key 생성 → `.streamlit/secrets.toml`에 저장 (git 제외)
2. 루트의 복사된 `.env` 삭제 (Compass 비밀값 포함 가능성)
3. Claude Code로 `docs/handoff-M0.md` 작업 → 생성된 `sql/fp_0001_init.sql`을 SQL Editor에서 적용
4. 2026-1 수강편람 PDF·본인 성적 엑셀 샘플을 `data/raw/`에 준비 (git 제외)
