# Agent 입출력 명세 (v0.1 초안, 2026-12-09)

> **현재 구현** (decisions 2026-12-16 "LangGraph Agent 적용"): `core/agent/graph.py`의 LangGraph 그래프. 아래 초안과 다른 점은 다음과 같다.
> - 도구는 5종이다: `get_progress`(T1), `recommend_courses`(T2+T4), `search_regulations`(T3), `get_credit_limit`(최대 신청 학점), `get_retake_courses`(재수강 가능 과목). 정본은 `core/agent/tools.py`
> - 도구 선택은 최대 2회, 한 번에 최대 4개. 두 번째는 규정 근거를 못 찾았을 때만 한다
> - 답변 JSON의 정본은 `core/agent/llm.py`의 `LlmAnswer`
>
> ```
> START → select(LLM) → tools → answer(LLM) + 코드 검증 → END
>            ↑                       │
>            └──── 규정 근거 부족 ────┘ (1회)
> 모델 실패 → 단일 호출(orchestrator) → 템플릿 답변
> ```

> 원칙: 도구가 숫자·후보·근거를 만들고, LLM은 고르고 설명한다. LLM 출력은 JSON Schema로 받고 Pydantic으로 재검증한다.
> 도구 입출력은 `core/models.py`·`core/agent/tools.py`의 Pydantic 모델이 정본이다. 이 문서와 다르면 코드를 고치고 문서를 갱신한다.

## 1. 오케스트레이터
- 입력: `StudentContext`(프로필 + 성적 행, `st.session_state`에서 화면이 넘김), 질문, 최근 대화(최대 N턴, 이전 추천·조건 포함).
- 오케스트레이터는 `core/agent/orchestrator.py`의 순수 함수다. Streamlit에 의존하지 않고, 진행 상황은 콜백(`on_step(tool_name)`)으로 화면에 알린다.
- 시스템 프롬프트에 "다음 학기 = `PLANNING_DISPLAY_TERM`"을 넣는다. LLM은 실제 데이터 학기(2026-1)를 몰라도 된다.
- 루프: LLM 호출 → 도구 호출 요청 실행 → 결과 전달, **최대 5회 도구 호출**. 초과 시 지금까지의 결과로 폴백 답변.
- 학생 정보와 학기는 LLM이 도구 인자로 넣지 않는다. 오케스트레이터가 `StudentContext`와 설정에서 주입한다(학기 가정 일관성).
- 도구 결과의 각 항목에는 **근거 ID**가 붙는다: `chunk:<id>`, `course:<code>`, `offering:<id>`, `progress:<bucket>`.
- 프레임워크(LangGraph vs 제공사 SDK 직접 사용)는 decisions D-1에서 확정.

## 2. 도구 4종

### T1 `analyze_progress`
- 입력: `{}` (학생은 서버가 주입)
- 처리(코드): `StudentContext.transcript` × `fp_graduation_rules` → 버킷별 합산. 성적표가 없으면 `{"error": "TRANSCRIPT_REQUIRED"}`. 재수강 대체 성적 제외, F·NP는 이수 학점 제외.
- 출력:
```json
{
  "rule_id": "DS-2018", "total": {"required": 130, "earned": 96, "remaining": 34},
  "buckets": [{"key": "MAJOR_REQUIRED", "label": "전공필수", "required": 0, "earned": 0, "remaining": 0, "evidence_id": "progress:MAJOR_REQUIRED"}],
  "missing_required_courses": [{"course_code": "000000", "name": "…"}],
  "retake_candidates": [{"course_code": "000000", "name": "…", "grade": "C+"}],
  "unmatched_rows": 2,
  "warnings": ["복수전공 계산 미지원"]
}
```
- 졸업요건 규칙이 없는 학과·학번이면 `{"error": "RULE_NOT_FOUND"}` → LLM은 지원 범위 밖임을 안내.

### T2 `search_offerings`
- 입력: `{"completion_types": ["전공필수"]?, "grade_years": [3]?, "course_codes": []?, "exclude_taken": true, "require_prereqs_met": true}` — 학기는 받지 않는다. 서버가 `PLANNING_DATA_TERM`으로 조회한다.
- 학년 적정성: 학생 학년 = `PLANNING_DISPLAY_TERM`의 연도·학기와 입학년도로 계산 (편입은 입력값 반영).
- 처리(코드): `course_offerings` 필터 → 기이수 제외 → `course_prerequisites`의 REQUIRED 충족 여부 표시 → 학수번호 단위로 분반 묶음.
- 출력: `{"term": "<PLANNING_DISPLAY_TERM>", "candidates": [{"course_code", "name", "credits", "completion_type", "grade_year", "sections": [...], "prereq_status": "MET|UNMET|UNKNOWN", "evidence_id": "course:<code>"}]}` (최대 30개, 잘리면 `truncated: true`)
- 조회 결과가 0건이면 `{"error": "NO_OFFERINGS"}` (설정 오류 의심 → 로그 경고).

### T3 `search_regulations`
- 입력: `{"query": "학기당 최대 신청학점", "top_k": 5}`
- 처리: 질문 임베딩 → `fp_match_handbook_chunks` RPC (키워드 보조 검색은 M2에서 필요 시 추가) → 상위 k 청크.
- 출력: `{"chunks": [{"id": "HANDBOOK-2026-1:p12:c3", "page_start": 12, "page_end": 12, "section_path": "...", "content": "...", "score": 0.81}]}`
- 최고 점수가 임계값 미만이면 `chunks: []` 와 `"low_confidence": true`.

### T4 `search_courses_semantic`
- 입력: `{"interest": "인공지능", "restrict_to": ["<course_code>", ...]?, "top_k": 10}`
- 처리: `fp_match_courses` RPC로 `fp_course_embeddings` 유사도 검색. `restrict_to`가 있으면 그 안에서만(T2 후보와 결합).
- 출력: `{"courses": [{"course_code", "name", "similarity", "overview_excerpt", "evidence_id": "course:<code>"}]}`

### 추천 순위 (코드, M4)
`priority = w1·미이수필수 + w2·잔여버킷기여 + w3·관심유사도 + w4·학년적정 − w5·선수과목미충족`. 가중치는 `core/recommend.py` 상수 + `rank_version`. LLM은 순위를 바꾸지 않고 상위 항목의 이유만 쓴다.

## 3. 최종 답변 JSON (LLM 출력 스키마)

```json
{
  "intent": "RECOMMEND | PROGRESS | REGULATION | MIXED | OUT_OF_SCOPE",
  "answer_markdown": "사용자에게 보일 본문. 숫자는 도구 결과 값만.",
  "recommendations": [
    {"course_code": "000000", "reason": "…", "evidence_ids": ["course:000000", "progress:MAJOR_REQUIRED"]}
  ],
  "citations": [{"evidence_id": "chunk:HANDBOOK-2026-1:p12:c3", "quote": "원문 일부(80자 이내)"}],
  "cannot_answer": false,
  "follow_up_contacts": ["학과 사무실"]
}
```

### 코드 검증 (실패 시 1회 재요청 → 그래도 실패하면 폴백 템플릿)
1. `recommendations[].course_code` ∈ 이번 턴 T2 후보 집합.
2. `evidence_ids`, `citations[].evidence_id` ∈ 이번 턴 도구 결과의 근거 ID.
3. `citations[].quote`가 해당 청크 `content`의 부분 문자열(공백 정규화 후).
4. `answer_markdown`의 숫자(학점·과목 수 등)는 도구 결과에 등장한 값의 집합에 포함 (학기·페이지·연도 형식은 예외 목록).
5. REGULATION 의도에서 `citations`가 비면 `cannot_answer: true`여야 한다.

## 4. 학기 표기
- 답변·화면의 학기는 항상 `PLANNING_DISPLAY_TERM`(2027-1)으로 쓴다. 인용 카드의 문서명은 `HANDBOOK_DISPLAY_LABEL` 설정을 따른다.
- 내부 ID·로그에는 실제 원본(2026-1)을 남긴다.

## 5. 고정 문구
- 고지: "이 답변은 참고용입니다. 최종 확인은 학교 공식 공지와 수강편람을 기준으로 해 주세요."
- 근거 없음: "수강편람에서 근거를 찾지 못했어요. {확인처}에 문의해 주세요."
