# 작업 지시: M0 Streamlit 앱 골격 + 기존 테이블 읽기 확인

> Claude Code에 "docs/handoff-M0.md 작업을 계획부터 보여줘"라고 요청한다.

## 목표
빈 저장소에 Streamlit 멀티페이지 앱 골격을 만들고, `core/repo.py`가 전용 secret key로 Compass 기존 테이블을 **읽기만** 해서
사이드바에 "다음 학기(2027-1) 개설강좌 N건"(실제 조회는 `term = PLANNING_DATA_TERM` = 2026-1)을 표시하게 한다.
이후 마일스톤이 쌓일 뼈대(설정·secrets·repo 허용 목록·화면 3개·테스트·CI)와 첫 SQL 파일을 갖춘다.

## 먼저 읽을 파일
- `CLAUDE.md` (특히 "과제용 전제", "DB 규칙", "비밀값")
- `docs/architecture.md` §2, §3, §5
- `docs/shared-contract.md`, `docs/data-schema.md` §0~1

## 해야 할 일
1. **Git 위생 먼저**
   - `.gitignore`: `.env`, `.env.*`, `.streamlit/secrets.toml`, `.venv/`, `__pycache__/`, `data/raw/`, `.pytest_cache/`, `.ruff_cache/`
   - 루트의 기존 `.env`는 다른 저장소에서 복사된 파일이다. **열거나 내용을 출력하지 말고**, 커밋되지 않는지만 `git status`로 확인한다.
   - `.streamlit/secrets.toml.example`: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `PLANNING_DATA_TERM="2026-1"`, `PLANNING_DISPLAY_TERM="2027-1"`,
     `HANDBOOK_DISPLAY_LABEL="2027-1학기 수강편람"`, `MAX_QUESTIONS_PER_SESSION=30`, `ACCESS_CODE=""`. LLM 키는 D-1 확정 후.
2. **프로젝트 설정** (uv, Python 3.12): streamlit, supabase, pydantic, pydantic-settings, pandas, openpyxl / dev: pytest, ruff.
   pytest 마커 `db`, `live` 등록, 기본 실행에서 제외.
3. **`core/config.py`**: Settings(pydantic-settings). 값은 환경변수 → (Streamlit에서 실행 시) `st.secrets` 순으로 읽되, `core`가 streamlit을 import하지 않도록
   `app.py`가 `st.secrets`를 Settings에 넘기는 방식으로 만든다. 학기 형식(`^\d{4}-(1|2|S|W)$`) 검증, 잘못되면 시작 실패.
4. **`core/repo.py`** (유일한 DB 출입구)
   - `READ_TABLES = {"departments","courses","course_offerings","course_prerequisites","course_syllabi"}` + `fp_` 테이블, `WRITE_TABLES` = `fp_` 접두사만.
   - 허용 목록 밖 테이블 접근, `fp_`가 아닌 테이블 쓰기 시 예외. `select("*")` 금지 — 컬럼은 `shared-contract.md`대로 명시.
   - 함수: `count_offerings(term)`, `list_departments()` (M0는 이 둘만).
   - supabase-py가 `sb_secret_` 형식 키를 지원하는 버전인지 문서·릴리스 노트로 확인하고 버전 하한을 `pyproject.toml`에 명시.
5. **화면 골격**: `app.py`(st.navigation, 사이드바 개설강좌 건수·고지문·동의 체크박스·"내 정보 지우기"), `pages/input.py`·`progress.py`·`chat.py`는 제목과 "준비 중" 안내만.
   DB 조회는 `st.cache_data(ttl=3600)`, 클라이언트는 `st.cache_resource`로 감싼다(`pages`/`app.py` 쪽에서).
6. **SQL**: `sql/fp_0001_init.sql` — `fp_schema_migrations` 생성 + RLS + service_role grant + 자기 이력 insert (`data-schema.md` §0·§1).
   **실행하지 말 것.** 파일만 만들고 사람이 SQL Editor에서 적용한다. `sql/README.md`에 적용 순서와 확인 쿼리를 적는다.
7. **테스트**
   - 단위: Settings 검증(잘못된 학기 → 실패), repo 허용 목록(읽기 금지 테이블·쓰기 금지 테이블 → 예외), `count_offerings`가 `term` 필터를 거는지(클라이언트 mock)
   - `-m db` 계약 테스트: `shared-contract.md`의 테이블·컬럼이 모두 조회되는지, 2026-1 개설강좌 건수 > 0
8. **CI**: `.github/workflows/ci.yml` — `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` (db·live 제외)
9. **문서**: `README.md`(실행·secrets 설정 방법), `docs/progress.md`에 M0 결과 추가

## 제약 조건
- 기존 테이블 insert/update/delete/DDL 금지. 개인정보 테이블(`users`, `user_*`, `auth_sessions`, `course_import_previews`) 조회 금지
- 코드·로그·화면·에러 메시지에 secret key 출력 금지
- `core/`는 streamlit import 금지
- Streamlit·supabase-py API는 문서를 확인하고 쓴다. 버전은 `uv add`가 고르는 최신 안정판
- 작은 단위 커밋, 한국어 한 줄 메시지

## 완료 기준
- `uv run ruff check . && uv run ruff format --check . && uv run pytest` 통과
- 사람이 secrets를 넣고 `uv run pytest -m db` 통과
- `uv run streamlit run app.py` 실행 시 사이드바에 "2027-1 개설강좌 N건" 표시, 3개 페이지 이동 가능
- `git status`에 `.env`, `.streamlit/secrets.toml`이 나타나지 않음
