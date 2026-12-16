# Sejong Compass — 제출 안내

세종대 학생이 성적표(엑셀)를 올리면 졸업요건을 분석하고, 다음 학기 과목을 추천하고, 학사규정 질문에 근거 쪽 번호와 함께 답하는 AI 서비스입니다.
Full Stack Programming 기말 프로젝트 · 김동현(1인 개발)

## 먼저 볼 것
| 보고 싶은 것 | 위치 |
|---|---|
| 실제 화면 | `docs/screenshots/` (가상 학생 데이터) |
| 전체 구조와 화면 흐름 | `docs/architecture.md` |
| AI Agent 설계와 답변 검증 | `docs/agent-spec.md`, 코드는 `core/agent/` |
| 설계 결정과 이유 | `docs/decisions.md` |

## 소스 코드
| 위치 | 내용 |
|---|---|
| `app.py`, `pages/`, `ui/` | Streamlit 화면: 정보 입력, 학업현황, AI 상담 |
| `core/transcript.py` | 성적표 엑셀 읽기(이름·학번은 버림) |
| `core/progress.py`, `core/credit_limit.py`, `core/recommend.py` | 졸업요건·최대 신청 학점·추천 계산 |
| `core/rag.py`, `core/embedding.py` | 수강편람·교과목 의미 검색 |
| `core/agent/` | LangGraph Agent, 도구 5개, 프롬프트, 답변 검증 |
| `core/repo.py` | 데이터베이스 접근 |
| `scripts/` | 수강편람 분할, 임베딩·졸업요건 적재 |
| `tests/` | 자동 테스트 |

## 개발 산출물
| 산출물 | 위치 |
|---|---|
| 프로젝트 기획서 | `docs/plan/` |
| 데이터 설계 | `docs/data-schema.md`, `docs/shared-contract.md` |
| DB 테이블 정의(SQL) | `sql/` |
| 졸업요건 규칙(2019~2026학년도 입학)과 검토 기록 | `data/rules/`, `docs/rules-review.md` |
| 검색 평가와 데이터 점검 보고서 | `docs/reports/` |
| 진행 기록, 커밋 이력 | `docs/progress.md`, `docs/git-history.txt` |
| 시연용 가상 성적표 3개 | `data/demo/` |

## 실행과 테스트
[uv](https://docs.astral.sh/uv/)를 설치한 뒤 이 폴더에서 실행합니다.

```bash
uv sync
uv run pytest                    # 자동 테스트 293개. 키 없이 실행됩니다
uv run streamlit run app.py      # 앱 실행. 아래 키가 필요합니다
```

앱을 실행하려면 Supabase와 Gemini API 키가 필요합니다. **보안을 위해 키는 이 압축파일에 넣지 않았습니다.** 설정 방법은 `README.md`에 있고, 키가 없을 때는 시연 영상과 `docs/screenshots/`로 동작을 확인할 수 있습니다.

## 알아 둘 점
- **학기 가정:** 2026-1학기 개설강좌와 수강편람을 다음 학기(2027-1) 자료로 가정했습니다. 화면에는 2027-1로 표시됩니다.
- **지원 범위:** 데이터사이언스 계열 1개 학과의 2019~2026학년도 입학생입니다. 다전공 학점은 계산하지 않습니다.
- **평가 범위:** 수강편람 검색은 36문항 중 89%에서 상위 5개 안에 정답이 있었습니다. 최종 답변의 정확도는 따로 측정하지 않았습니다.
- **개인정보:** 실제 학생의 성적표는 들어 있지 않습니다. 앱도 성적을 DB에 저장하지 않습니다.

## 출처
- 수강편람·개설강좌: 세종대학교 2026-1학기 자료. 수강편람 PDF 원본은 넣지 않았습니다.
- 개설강좌·교과목 테이블: 팀 프로젝트 Sejong Compass(별개 서비스)의 데이터 구조를 가져와 읽기 전용으로 사용했습니다. `fp_`로 시작하는 테이블은 이 프로젝트에서 새로 만들었습니다.
- 개발 과정에서 생성형 AI 코딩 도구(Claude Code)를 사용했습니다. 작업 규칙은 `CLAUDE.md`에 있습니다.
