# Sejong Compass FP — 세종대 AI 수강 나침반

세종대 재학생이 학과·입학년도와 기이수 성적표(엑셀)를 입력하면 수강편람·개설강좌·교과목 개요를 근거로
① 졸업요건 대비 학업현황 분석, ② 다음 학기 수업 추천, ③ 수강신청·학사규정 Q&A를 제공하는 Streamlit 앱.

> 팀 프로젝트 Sejong Compass(커리어 로드맵)와 별개 서비스다. 별도 Supabase 프로젝트 "Sejong Compass FP"에 있는 학사 테이블을 **읽기만** 하고,
> 이 서비스의 데이터는 `fp_` 접두사 테이블에 둔다. 설계는 [docs/](docs/)와 [CLAUDE.md](CLAUDE.md) 참고.

## 준비
- [uv](https://docs.astral.sh/uv/) (Python 3.12는 uv가 설치: `uv python install 3.12`)
- 이 서비스 전용 Supabase secret key (`sb_secret_...`, 대시보드 → Project Settings → API Keys)

```bash
uv sync
```

## secrets 설정
```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```
`.streamlit/secrets.toml`에 `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`를 채운다. 이 파일은 git에 올라가지 않는다.

| 이름 | 설명 |
|---|---|
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | Supabase 접속 (서버에서만 사용) |
| `GEMINI_API_KEY` | Gemini 임베딩·답변 생성. 없으면 AI 설명과 수강편람 검색 없이 동작 |
| `LLM_MODEL`, `LLM_FALLBACK_MODEL` | 답변 생성 모델과 실패 시 쓰는 보조 모델 |
| `PLANNING_DATA_TERM` | DB 조회 학기 (`2026-1`) |
| `PLANNING_DISPLAY_TERM` | 화면·답변 표기 학기 (`2027-1`) — 과제용 가정 |
| `HANDBOOK_DISPLAY_LABEL` | 수강편람 표기 이름 |
| `MAX_QUESTIONS_PER_SESSION` | 세션당 AI 질문 수 상한 |
| `ACCESS_CODE` | 접근 코드 (비어 있으면 끔) |

- 같은 이름의 **환경변수가 있으면 secrets.toml보다 우선**한다.
- 학기 형식(`YYYY-1|2|S|W`)이 틀리면 앱이 시작하지 않는다.
- 설정은 프로세스 단위로 캐시되므로 secrets를 바꾼 뒤에는 앱을 다시 시작한다.

## DB 스키마
`sql/fp_NNNN_*.sql`을 SQL Editor에서 사람이 직접 적용한다. 순서와 확인 쿼리는 [sql/README.md](sql/README.md).

## 실행
```bash
uv run streamlit run app.py
```
사이드바에 "2027-1 개설강좌 N건"이 보이면 DB 읽기가 정상이다. (실제 조회는 `term = PLANNING_DATA_TERM`)

시연용 가상 성적표 3개는 `data/demo/`에 있다(`scripts/make_demo_transcript.py`로 생성). 입력값은 다음과 같다.

| 파일 | 학과 | 입학년도 | 졸업인증 |
|---|---|---|---|
| `demo_transcript.xlsx` | 인공지능데이터사이언스학과 | 2025 | 없음 |
| `demo_freshman.xlsx` | 인공지능데이터사이언스학과 | 2026 | 없음 |
| `demo_senior.xlsx` | 데이터사이언스학과 | 2023 | 영어졸업인증 |

## 제출용 압축파일
```bash
uv run python -m scripts.build_submission   # data/build/sejong-compass-fp-submission.zip
```
커밋된 파일만 담으므로 비밀값과 실제 성적표는 들어가지 않는다.

## 테스트·린트
```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest   # 단위 테스트 (DB·LLM 호출 없음)
uv run pytest -m db     # 실제 DB 읽기 계약 테스트 (secrets 필요)
uv run pytest -m live   # 실제 LLM·임베딩 호출 (M2 이후)
```

## 개인정보
학생 정보와 성적은 브라우저 세션(`st.session_state`)에만 있고 DB에 저장하지 않는다. 이름·학번은 받지 않는다.
분석·추천은 참고용이며 **최종 확인은 학교 공식 공지 기준**이다.
