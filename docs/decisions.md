# 결정 로그

> 같은 날 결정이 여러 번 바뀌었다. 취소된 항목은 ~~취소선~~과 대체 항목을 남긴다.

## 2026-12-09 서비스 분리 (별도 저장소, 같은 Supabase)
- 결정: 팀 프로젝트 Sejong Compass와 별도 저장소(`sejong-compass-fp`)로 운영하되 같은 Supabase 프로젝트의 학사 데이터를 재사용한다.
- 이유: 학사 참조 데이터(교과목·개설강좌·수업계획서)를 한 벌로 유지.
- 대안(채택 안 함): DB 복제(데이터 두 벌), Compass API 호출(결합·인증)
- 영향 범위: data

## ~~2026-12-09 shared 뷰 + 전용 role(fp_app) + fp 스키마~~ → 아래 "DB 접속: 전용 secret key"로 대체

## 2026-12-09 DB 접속: 이 서비스 전용 secret key + 기존 테이블 읽기 전용 + fp_ 새 테이블
- 결정: Supabase 대시보드에서 이 서비스 전용 secret key(`sb_secret_...`, 이름 `sejong-compass-fp`)를 새로 만들어 supabase-py로 접속한다.
  Compass 기존 테이블은 SELECT만 하고(`shared-contract.md`), 기존 테이블 변경이 필요하면 바꾸지 않고 `fp_` 접두사 새 테이블을 `public`에 만든다.
  스키마 변경은 `sql/fp_NNNN_*.sql`을 사람이 SQL Editor에서 적용하고 `fp_schema_migrations`에 기록한다.
- 이유: Compass 저장소에 role·뷰 작업을 하지 않아도 되고 바로 시작할 수 있다. 키를 서비스별로 따로 두면 이 서비스 키만 폐기·교체할 수 있다.
  `fp_` 접두사 + `public` 스키마는 Data API 노출 설정을 바꾸지 않고 supabase-py로 바로 쓸 수 있다.
- 대안(채택 안 함): 전용 Postgres role + shared 뷰(권한으로 강제되지만 Compass 쪽 작업 필요), Compass의 기존 service_role 키 공유(폐기 시 Compass도 영향), DB 비밀번호 직접 접속(DDL까지 가능)
- 영향 범위: data / app
- 남는 위험: secret key는 RLS를 우회하는 전체 권한이다. 기존 테이블 보호는 **코드 규칙**(`core/repo.py` 허용 목록, 리뷰)에 의존한다.
  키는 서버(Streamlit secrets)에만 두고, 유출 시 대시보드에서 이 키만 삭제한다.

## 2026-12-09 MVP 범위
- 결정: 기능 3개(학업현황·추천·규정 Q&A), 학과 1개(데이터사이언스학과)의 졸업요건부터. 시간표 생성·복수전공 계산은 제외.
- 이유: 1인 7주 일정. 기획서 범위 그대로.
- 영향 범위: 전체

## 2026-12-09 졸업요건은 이 서비스가 직접 구조화
- 결정: 학과·학번별 졸업요건을 수강편람 PDF에서 사람 검수로 `data/rules/*.json` → `fp_graduation_rules`에 둔다.
- 이유: Compass DB에 `curricula` 테이블이 설계만 있고 실제로 없다(2026-12-02).
- 대안(채택 안 함): Compass에 curricula 구현 요청 (일정 의존)
- 영향 범위: data / app

## 2026-12-09 과제용 학기 가정: 2026-1 데이터를 2027-1로 사용
- 결정: 개설강좌·수업계획서·수강편람 모두 2026-1 것을 "다음 학기(2027-1)"로 가정한다.
  DB 학기 값은 그대로 두고 설정 `PLANNING_DATA_TERM=2026-1`(조회), `PLANNING_DISPLAY_TERM=2027-1`(표기)로 분리한다.
  내부 ID·인용 메타에는 실제 원본(2026-1)을 기록한다.
- 이유: 과제 기간 안에 2027-1 데이터가 공개되지 않는다. 2026-1은 이미 DB에 있다. 실제 데이터가 나오면 설정 두 개만 바꾸면 된다.
- 대안(채택 안 함): DB에 2027-1로 복사 적재(가짜 데이터가 Compass DB에 섞임), 2027-1 수집 대기
- 영향 범위: data / app / ai

## ~~2026-12-09 로그인 없이 익명 세션 (헤더 토큰 + fp.sessions)~~ → 아래 "Streamlit 단일 앱"으로 대체

## 2026-12-09 Streamlit 단일 앱, 학생 데이터는 세션 상태에만
- 결정: 화면과 서버 로직을 Streamlit 한 앱으로 만든다(FastAPI·React 없음). 로그인 없이 학생 정보(학과·입학년도·편입·성적)는
  `st.session_state`에만 두고 DB에 저장하지 않는다. 이름·학번은 받지 않는다. 피드백(👍/👎)과 LLM 사용 로그만 `fp_` 테이블에 남긴다.
  계산·DB·LLM 로직은 Streamlit에 의존하지 않는 `core/`에 두어 테스트한다.
- 이유: 1인 7주 과제에서 프론트·백엔드·API 계약을 따로 유지할 시간이 없다. Streamlit 세션 상태가 "로그인 없음" 요구와 그대로 맞고,
  개인 성적을 DB에 남기지 않아 개인정보 부담이 가장 작다.
- 대안(채택 안 함): FastAPI + React(기획서 원안, 공수 큼), 익명 세션 DB 저장(불필요한 개인정보 보관)
- 영향 범위: 전체. **기획서의 개발환경(FastAPI·React·TypeScript)과 달라지므로 최종 보고서에 변경 사유 기록**
- 남는 위험: 공개 URL에서 누구나 LLM을 호출할 수 있다 → 세션당 질문 수 상한 + 선택적 접근 코드(`ACCESS_CODE`).

## 2026-12-09 supabase-py 버전 하한 `>=2.34.1`
- 결정: `pyproject.toml`에 `supabase>=2.34.1`(M0 시점 최신 안정판)을 둔다. 3.0 pre-release는 쓰지 않는다.
- 근거: 2.34.1 소스(`supabase/_sync/client.py`)에 키를 JWT 형식으로 검사하는 코드가 없고, 키를 `apiKey` 헤더(와 `Authorization: Bearer`)로 보낸다.
  릴리스 노트에서 `sb_secret_` 지원 시작 버전을 명시한 문구는 찾지 못해, 확인한 버전을 하한으로 삼았다.
  실제 동작은 `uv run pytest -m db`로 확인한다.
- 영향 범위: app

## 2026-12-09 fp_ 테이블은 anon·authenticated 권한 회수
- 결정: data-schema.md §0 공통 블록에 더해 `revoke all on public.fp_x from anon, authenticated;`를 둔다.
- 이유: `public` 스키마의 기본 권한으로 새 테이블에 anon·authenticated grant가 붙는다. RLS(정책 없음)로 이미 막히지만 이중 방어.
  기존 객체가 아니라 `fp_` 테이블에만 적용하므로 Compass에 영향 없음.
- 영향 범위: data

---

# 미결 사항 (M0에서 확정)

## D-1 LLM·임베딩 제공사와 Agent 프레임워크
- 기획서: "GPT, Claude, Gemini 계열 중 비교 후 확정", "LangChain/LangGraph로 Agent 구성".
- 검토 기준: 한국어 tool-calling 정확도, JSON Schema 출력 지원, 한국어 임베딩 품질, 가격·무료 쿼터.
- 추천(검토용): Gemini(Compass에서 키·사용 경험 있음) + SDK 직접 tool-calling으로 시작, 복잡해지면 LangGraph.
  도구 4개·최대 5회 루프라 프레임워크 없이도 충분하고 JSON 검증·재시도를 직접 통제하기 쉽다.
- 할 일: 규정 질문 10개로 후보 2개 비교 후 기록. 모델·가격은 공식 문서로 확인. 임베딩 차원 N 확정 → `fp_0002` SQL.

## ~~D-2 인증 방식~~ → 로그인 없음 (Streamlit 세션 상태)
## ~~D-3 마이그레이션 도구~~ → SQL 파일 수동 적용 + `fp_schema_migrations` (secret key 결정에 포함)
## ~~D-4 성적표 원본 저장~~ → 저장하지 않음

## D-5 서비스 이름
- 기획서 이름이 팀 프로젝트와 같은 "Sejong Compass". 발표·배포 URL에서 구분 이름 필요(현재 작업명 "Sejong Compass FP").

## ~~D-6 배포~~ → 배포하지 않음 (2026-12-09 확정)
- 결정: 공개 배포하지 않고 로컬 실행으로 시연·평가한다. secret key는 로컬 `.streamlit/secrets.toml`에만 둔다.
- 영향: 공개 URL 남용 위험이 없어진다. `MAX_QUESTIONS_PER_SESSION`은 LLM 비용 상한으로 유지하고, `ACCESS_CODE`는 비워 둔다(꺼짐).
- (이전 후보: Streamlit Community Cloud / Docker로 Render 등)
