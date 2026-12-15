# Sejong Compass FP — 세종대 AI 수강 나침반

세종대 재학생이 학과·입학년도와 기이수 성적표(엑셀)를 입력하면, 수강편람·개설강좌·교과목 개요를 근거로
① 졸업요건 대비 학업현황을 분석하고 ② 다음 학기 수업을 추천하고 ③ 수강신청·학사규정 질문에 답하는 **AI 채팅 서비스**.
1인 개발(김동현), 과제용. 기획서 원본: `docs/plan/`.

> 이름 주의: 팀 프로젝트 **Sejong Compass**(커리어 로드맵, 저장소 `sejong-compass`)와 **별개 서비스**다.
> DB도 팀 프로젝트와 다른 **별도 Supabase 프로젝트 "Sejong Compass FP"**를 쓴다. 이 안에 Compass와 같은 구조의 학사 테이블(이하 "기존 테이블")이 있다.
> **기존 테이블은 읽기만** 하고 이 서비스의 데이터는 `fp_` 접두사 새 테이블에 둔다.

## 과제용 전제 (반드시 지킬 것)
- **학기 가정:** 2026-1학기 데이터를 "다음 학기(2027-1)"로 가정한다. 개설강좌·수업계획서·수강편람 모두 2026-1 것을 쓴다.
  - DB의 실제 학기 값(`2026-1`)은 건드리지 않는다. 설정 두 개로만 다룬다: `PLANNING_DATA_TERM=2026-1`(조회), `PLANNING_DISPLAY_TERM=2027-1`(화면·답변 표기).
  - 코드에 `2026-1`/`2027-1`을 하드코딩하지 않는다. 학년 계산 등 "현재 시점"은 `PLANNING_DISPLAY_TERM` 기준.
  - 수강편람 문서 ID·인용 메타에는 실제 원본(2026-1)을 기록하고, 화면 표기만 `HANDBOOK_DISPLAY_LABEL`을 따른다.
- **로그인 없음:** 학생 정보(학과·입학년도·편입 여부·성적)는 `st.session_state`에만 둔다. **개인 성적을 DB에 저장하지 않는다.**
  브라우저를 새로고침하거나 세션이 끝나면 사라진다. 이름·학번은 받지 않고, 성적표에 있으면 파싱 단계에서 버린다.

## 기술 스택
- **Streamlit 단일 앱** (화면 + 서버 로직). Python 3.12, uv, Pydantic v2, pytest, ruff
- DB: Supabase(Postgres + pgvector) — 별도 프로젝트 "Sejong Compass FP"(Compass 운영 프로젝트 아님). 접속은 **supabase-py + 이 서비스 전용 secret key**(`sb_secret_...`)
- AI: LLM(tool-calling) + 임베딩 모델. 제공사·모델은 `docs/decisions.md` D-1에서 확정.
  모델명·가격·쿼터는 자주 바뀌므로 `core/config.py` 한 곳에서 관리하고 쓰기 전에 공식 문서로 확인
- 배포: **하지 않는다.** 로컬 실행(`uv run streamlit run app.py`)으로 시연·평가 (D-6)

## 디렉터리
```
app.py                  # 진입점: st.navigation, 공통 사이드바(입력 요약·고지문)
pages/
  input.py              # ① 정보 입력: 학과·입학년도·편입, 성적 엑셀 업로드 → 미리보기 → 확정
  progress.py           # ② 학업현황: 진행률, 미이수 필수, 재수강 후보 (LLM 없음)
  chat.py               # ③ AI 상담: 채팅, 추천 카드, 근거 펼치기, 👍/👎
ui/                     # 재사용 위젯 (추천 카드, 진행률 바, 인용 카드)
core/                   # Streamlit을 import하지 않는 순수 로직 (테스트 대상)
  config.py             # pydantic-settings (st.secrets / 환경변수)
  models.py             # Pydantic 모델 (도메인·도구 입출력·LLM 출력)
  transcript.py         # 성적 엑셀 파싱
  progress.py           # 졸업요건 계산 (결정적)
  recommend.py          # 후보 필터·우선순위 (결정적)
  repo.py               # Supabase 접근 — 기존 테이블 읽기 / fp_* 읽기쓰기 (유일한 DB 출입구)
  rag.py                # 수강편람·교과목 임베딩 검색
  agent/                # orchestrator.py, tools.py, llm.py, prompts/<name>.v<N>.md
scripts/                # 1회성 적재: 수강편람 청킹·임베딩, 교과목 임베딩, 졸업요건 JSON 적재
sql/                    # fp_NNNN_*.sql — 사람이 Supabase SQL Editor에서 수동 적용
data/rules/             # 학과·학번별 졸업요건 JSON (검수본: 사람 또는 위임 검수)
data/raw/               # 수강편람 PDF·성적표 샘플 (git 제외)
tests/
docs/
```
**규칙:** `pages/`·`ui/`는 화면만 맡고 계산·DB·LLM 호출은 `core/` 함수를 부른다. `core/`는 `streamlit`을 import하지 않는다
(캐시 데코레이터는 `pages/`나 `app.py` 쪽에서 감싼다).

## 설계 문서 (구현 전에 먼저 읽을 것)
- `docs/architecture.md` — 화면·흐름·마일스톤
- `docs/shared-contract.md` — **Compass 기존 테이블 중 읽는 것과 컬럼** (읽기 계약)
- `docs/data-schema.md` — `fp_*` 새 테이블 설계
- `docs/agent-spec.md` — Agent 도구 4종, 답변 JSON 스키마, 근거 검증
- `docs/decisions.md` — 결정 로그 / 미결 · `docs/progress.md` — 진행 상황
- `docs/handoff-*.md` — 단위 작업 지시문

## DB 규칙 (가장 중요 — 기존 테이블 변경 금지)
- secret key는 RLS를 우회하는 전체 권한 키다. **권한이 아니라 코드 규칙으로** 지킨다:
  - **기존 테이블(`fp_` 접두사가 아닌 모든 테이블·뷰)은 SELECT만.** insert/update/upsert/delete로 변경하지 않는다.
  - 기존 테이블에 컬럼·인덱스·제약이 더 필요하면 **기존 테이블을 바꾸지 말고 `fp_` 새 테이블**을 만들어 학수번호 등 키로 연결한다.
  - 기존 테이블·함수·뷰·트리거·확장·RLS 정책에 대한 DDL 금지. 새 객체는 모두 `fp_` 접두사(테이블·함수·인덱스).
  - DB 접근은 `core/repo.py`만. repo는 읽기 허용 테이블 목록과 쓰기 허용 테이블(`fp_*`) 목록을 상수로 두고 그 밖이면 예외를 낸다.
  - 개인정보 테이블(`users`, `user_courses`, `auth_sessions`, `user_*`, `course_import_previews`, `auth.*`)은 **읽지도 않는다.**
- 스키마 변경은 `sql/fp_NNNN_*.sql` 파일로만 작성하고 **사람이 SQL Editor에서 적용**한다. 앱·스크립트는 DDL을 실행하지 않는다.
  `supabase_migrations.schema_migrations`에는 기록하지 않는다(Compass에서 온 번호와 충돌). 적용 이력은 `fp_schema_migrations`에 남긴다.
- 새 테이블은 RLS를 켜고 anon·authenticated 정책을 두지 않는다(서버의 secret key만 접근).

## AI 설계 원칙
- **계산은 코드, 설명은 LLM.** 학점 합산·잔여 학점·졸업요건 충족·선수과목 확인·학년 적정성·추천 우선순위는 `core/`에서 결정적으로 계산한다.
  LLM은 의도 파악, 도구 선택, 결과 설명, 관심 분야 해석만 한다. 답변의 숫자는 도구 결과에 있는 값만 쓴다(코드가 검사).
- **근거 없으면 답하지 않는다.** 규정 답변은 수강편람 청크 ID + 페이지를 인용하고, 인용이 검색 결과에 실제로 있는지 코드가 검증한다.
- **추천 과목은 DB에 있는 학수번호로만.** 도구가 만든 후보 안에서만 고른다(코드 검증).
- LLM 최종 출력은 JSON Schema로 받고 Pydantic으로 재검증. 자유 텍스트 파싱 금지.
- 프롬프트는 `core/agent/prompts/<name>.v<N>.md`, 결과에 `prompt_version` 기록.
- LLM 없이도 동작하는 폴백(도구 결과를 템플릿 문장으로)을 먼저 만든다.
- 테스트에서 LLM·임베딩·Supabase 호출은 mock. 실제 호출은 `-m live`, 실제 DB는 `-m db` 마커.
- 모든 화면에 "최종 확인은 학교 공식 공지 기준" 고지 표시.

## 비밀값
- `.streamlit/secrets.toml`(git 제외)에만 둔다: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, LLM 키. 예시는 `.streamlit/secrets.toml.example`.
- 키 값을 코드·로그·커밋·화면·에러 메시지에 출력하지 않는다. 루트 `.env`는 다른 저장소에서 복사된 파일이므로 열지도 쓰지도 않는다.
- LLM 프롬프트·로그에 성적 원본 행 전체를 넣지 않는다. 도구 결과 요약만 넘긴다.

## 작업 방식
- 기능 하나 = 브랜치 하나. 구현 전에 계획을 먼저 보여주고 승인받기
- 순서: 모델(Pydantic) → 테스트 → 구현 → `uv run ruff check . && uv run pytest` 통과 확인
- 작은 단위로 커밋, 한국어 한 줄 메시지
- 모르는 라이브러리 API(Streamlit, supabase-py, LLM SDK)는 추측하지 말고 문서 확인
- 설계를 바꾸면 `docs/decisions.md`, 작업을 끝내면 `docs/progress.md` 갱신

## 명령어
- 실행: `uv run streamlit run app.py`
- 테스트: `uv run pytest`
- 린트: `uv run ruff check . --fix && uv run ruff format .`
