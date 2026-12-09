# 진행 상황

## 2026-12-09 (착수)
### 완료
- 기획서 확정, 설계 문서 작성: CLAUDE.md, architecture.md, shared-contract.md, data-schema.md, agent-spec.md, decisions.md
- 확정: Streamlit 단일 앱 / 로그인 없음(세션 상태) / 2026-1을 2027-1로 가정 / 전용 secret key + 기존 테이블 읽기 전용 + `fp_` 새 테이블

### 미결
- D-1 LLM·임베딩·프레임워크, D-5 서비스 이름, D-6 배포 (decisions.md)

### 다음 할 일
1. Supabase 대시보드에서 이 서비스 전용 secret key 생성 → `.streamlit/secrets.toml`에 저장 (git 제외)
2. 루트의 복사된 `.env` 삭제 (Compass 비밀값 포함 가능성)
3. Claude Code로 `docs/handoff-M0.md` 작업 → 생성된 `sql/fp_0001_init.sql`을 SQL Editor에서 적용
4. 2026-1 수강편람 PDF·본인 성적 엑셀 샘플을 `data/raw/`에 준비 (git 제외)
