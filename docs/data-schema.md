# fp_ 테이블 설계 (v0.3, 2026-12-10)

> 이 서비스가 만드는 테이블. **별도 Supabase 프로젝트 "Sejong Compass FP"의 `public` 스키마에 `fp_` 접두사**로 둔다(supabase-py Data API로 바로 접근하기 위함).
> 기존 테이블은 `shared-contract.md`대로 읽기만 하고, 필요한 확장 정보는 여기 새 테이블로 만든다.
> DDL 초안이다. 실제 적용은 `sql/fp_NNNN_*.sql`을 사람이 SQL Editor에서 실행한다.

## 0. 공통 규칙
- 모든 객체 이름은 `fp_`로 시작(테이블·함수·인덱스·트리거). 기존 객체를 참조하는 FK를 걸지 않는다
  (학수번호는 text로 저장하고 조회 시 `courses`와 코드로 연결 — Compass 쪽 변경이 이 테이블 적재를 막지 않게).
- 각 SQL 파일 끝에 공통 블록:
  ```sql
  alter table public.fp_x enable row level security;      -- 정책 없음 → anon·authenticated 거부
  revoke all on public.fp_x from anon, authenticated;     -- public 기본 권한 회수 (이중 방어)
  grant select, insert, update, delete on public.fp_x to service_role;   -- Data API 노출 설정과 무관하게 명시
  insert into public.fp_schema_migrations (version, name) values ('fp_0002', '...');
  ```
- 함수는 `set search_path = ''`로 고정하고 본문에서 스키마를 명시한다(Compass 0017과 같은 보안 규칙).
- `pgvector`는 이미 `public`에 설치돼 있다(`public.vector`). 확장을 새로 만들거나 옮기지 않는다.
- 임베딩 차원 `N` = 1536 (`gemini-embedding-2`, decisions 2026-12-16 "임베딩 모델·차원"). 설정 `EMBEDDING_DIM`과 같아야 한다.
- 개인 성적은 어떤 `fp_` 테이블에도 저장하지 않는다.

## 1. 적용 이력 — `sql/fp_0001_init.sql`
```sql
create table public.fp_schema_migrations (
  version    text primary key,                 -- 'fp_0001'
  name       text not null,
  applied_at timestamptz not null default now()
);
```

## 2. 졸업요건
```sql
create table public.fp_graduation_rules (       -- 학과 × 입학년도 범위별 규칙 1건
  id              text primary key,             -- 'DS-2018'
  dept_code       text not null,                -- departments.code
  admission_from  int  not null,
  admission_to    int  not null,
  program_years   int  not null default 4,      -- 수업연한 (건축학 5)
  rule            jsonb not null,               -- data/rules/*.json (형식: core/rules.py GraduationRule)
  source_pages    int[] not null,               -- 근거 수강편람 페이지
  handbook_id     text not null,                -- fp_handbook_documents.id
  verified_by     text not null,                -- 검수 표시: 사람 또는 위임 검수 (검수 전 규칙은 적재 안 함)
  rule_version    text not null,
  created_at      timestamptz not null default now()
);
```
`rule` 형식은 `core/rules.py`의 `GraduationRule`이 정한다. 검수 기록은 `docs/rules-review.md`. `AIDS-2026`에서 줄인 예:
```json
{
  "id": "AIDS-2026", "dept_code": "3516", "admission_from": 2026, "admission_to": 2026, "program_years": 4,
  "total_credits": "130", "major_dept_codes": ["3516"],
  "buckets": [
    {"key": "MAJOR_REQUIRED", "label": "전공필수", "min_credits": "24", "completion_types": ["전공필수"],
     "required_courses": [{"name": "데이터분석개론", "course_code": "010142", "credits": "3", "when": "2-1",
                           "sources": [{"url": "https://www.sejong.ac.kr/curriculum/…", "retrieved": "2026-12-10"}]}],
     "course_policy": "all",
     "sources": [{"page": 37, "note": "필수(B) 24"}]}
  ],
  "certifications": ["영어졸업인증", "고전독서졸업인증", "소프트웨어코딩졸업인증"], "certifications_required": 2,
  "certifications_exempt_admission": ["편입학"],
  "user_checks": [{"key": "SECOND_MAJOR_MAJOR_BASIC", "bucket": "MAJOR_BASIC",
                   "message": "… 학과 사무실에서 확인하세요.", "sources": [{"page": 101}]}],
  "handbook_id": "HANDBOOK-2026-1", "rule_version": "2026-12-10.2",
  "verified_by": "Claude 2026-12-10 (사용자 위임 검수)", "sources": [{"page": 34, "note": "졸업이수학점 130"}]
}
```
- 생략한 필드: `second_majors`(다전공별 학점), `recognitions`(타 학과 과목 전공 인정, 추천용), `notes`, 버킷의 `area_choice`(균형교양 영역).
- `course_policy`: `all` = 목록 과목을 모두 이수 / `reference` = 목록은 안내용, 충족은 `min_credits`로만 판정.
- `user_checks`: 근거를 찾지 못한 판단. 화면에 "별도 확인 필요"로 그대로 보여 준다.

## 3. 수강편람 RAG — `sql/fp_0003_handbook.sql`
임베딩: `gemini-embedding-2` · **1536차원**(`N`, decisions 2026-12-16 "임베딩 모델·차원"). 청킹 규칙은 decisions 2026-12-10 "수강편람 청킹·적재".
```sql
create table public.fp_handbook_documents (
  id            text primary key,               -- 실제 원본 기준 'HANDBOOK-2026-1'
  term          text not null,                  -- '2026-1' (표기는 HANDBOOK_DISPLAY_LABEL)
  title         text not null,
  file_name     text not null,
  file_sha256   text not null,
  page_count    int  not null,
  published_url text,
  ingested_at   timestamptz not null default now()
);

create table public.fp_handbook_chunks (
  id           text primary key,                -- 'HANDBOOK-2026-1:p12:c3' (인용 ID)
  handbook_id  text not null references public.fp_handbook_documents(id) on delete cascade,
  page_start   int  not null,
  page_end     int  not null,
  section_path text,                            -- '1. 수강신청 안내 > 가. 수강신청 학점'
  kind         text not null check (kind in ('TEXT','TABLE')),
  content      text not null,                   -- 표는 마크다운 행
  embedding    public.vector(1536) not null,
  embed_model  text not null,                   -- 질문도 같은 모델로 임베딩한다
  created_at   timestamptz not null default now()
);
create index fp_handbook_chunks_doc_idx on public.fp_handbook_chunks (handbook_id, embed_model);
-- 청크 405개(2026-1)라 벡터 인덱스 없이 순차 검색. 필요 시 hnsw 추가(vector는 2000차원까지).
-- 키워드 검색용 tsv 컬럼은 두지 않는다(simple 사전은 한국어 조사를 떼지 못함). 보조 검색은 M2에서 판단.

create table public.fp_course_embeddings (      -- courses.overview(+objectives) 임베딩. courses를 바꾸지 않고 확장 (M1-5)
  course_code  text not null,
  embed_model  text not null,
  source_hash  text not null,                   -- 원문 해시 (바뀌면 재생성)
  embedding    public.vector(1536) not null,
  created_at   timestamptz not null default now(),
  primary key (course_code, embed_model)
);
```

### 검색 함수 (supabase-py `rpc()`로 호출, `core/repo.py` `RPC_FUNCTIONS`에 있는 것만)
```sql
create function public.fp_match_handbook_chunks(query_embedding public.vector(1536), match_count int, doc_id text, model text)
returns table (id text, page_start int, page_end int, section_path text, kind text, content text, similarity double precision)
language sql stable set search_path = '' as $$
  select c.id, c.page_start, c.page_end, c.section_path, c.kind, c.content,
         1 - (c.embedding operator(public.<=>) query_embedding) as similarity
  from public.fp_handbook_chunks c
  where c.handbook_id = doc_id and c.embed_model = model
  order by c.embedding operator(public.<=>) query_embedding
  limit least(greatest(match_count, 1), 50);
$$;

create function public.fp_match_courses(query_embedding public.vector(1536), match_count int, model text, restrict_codes text[] default null)
returns table (course_code text, similarity float)
language sql stable set search_path = '' as $$ ... $$;   -- restrict_codes가 있으면 그 안에서만 (M1-5)
```
- 함수 실행 권한: `revoke execute on function ... from public, anon, authenticated; grant execute ... to service_role;`
- 모델이 다른 청크는 비교하지 않는다(`embed_model` 조건). 모델·차원을 바꾸면 새 `fp_` SQL로 컬럼·함수를 바꾸고 다시 적재한다.

## 4. 피드백·로그 (개인 성적 원본 없음)
```sql
create table public.fp_feedback (
  id             uuid primary key default gen_random_uuid(),
  session_hash   text not null,                 -- Streamlit 세션별 랜덤 ID의 해시 (같은 세션 묶음용, 사람 식별 불가)
  rating         smallint not null check (rating in (-1, 1)),
  comment        text,
  question       text not null,
  answer         jsonb not null,                -- 검증된 답변 JSON (추천 과목·인용 포함, 성적 행 없음)
  intent         text,
  prompt_version text,
  model          text,
  created_at     timestamptz not null default now()
);

create table public.fp_llm_runs (               -- 비용·지연 추적
  id             uuid primary key default gen_random_uuid(),
  session_hash   text not null,
  model          text not null,
  input_tokens   int, output_tokens int, latency_ms int,
  tool_calls     text[],                        -- 호출한 도구 이름만
  status         text not null,                 -- OK | VALIDATION_RETRY | FALLBACK | ERROR
  error_code     text,
  created_at     timestamptz not null default now()
);
```
- 답변 본문에 학생의 잔여 학점 등 수치가 들어갈 수 있다 → 동의 문구에 "피드백을 누르면 질문·답변이 개선 목적으로 보관됨"을 명시.
