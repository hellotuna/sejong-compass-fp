-- fp_0003_handbook: 수강편람 RAG — 문서·청크(임베딩)와 검색 함수
--
-- 적용: 사람이 Supabase SQL Editor에서 실행한다. fp_0001 적용 후(fp_0002와 순서 무관).
-- 원본: scripts/build_handbook_chunks.py → data/build/handbook/ → scripts/load_handbook.py --apply 로 적재.
-- 임베딩 차원 1536 = core/config.py EMBEDDING_DIM. 모델·차원을 바꾸면 새 fp_ SQL로 컬럼·함수를 바꾸고 다시 적재한다.
-- pgvector는 Compass가 public에 설치해 둔 것을 쓴다(public.vector). 확장을 만들거나 옮기지 않는다.
-- 청크가 수백 개라 벡터 인덱스 없이 순차 검색한다. 필요해지면 hnsw 인덱스를 새 fp_ SQL로 추가한다.

begin;

create table if not exists public.fp_handbook_documents (
  id             text primary key,                -- 실제 원본 기준 'HANDBOOK-2026-1' (화면 표기는 HANDBOOK_DISPLAY_LABEL)
  term           text not null,                   -- '2026-1'
  title          text not null,
  file_name      text not null,
  file_sha256    text not null,
  page_count     int  not null check (page_count > 0),
  published_url  text,
  ingested_at    timestamptz not null default now()
);

create table if not exists public.fp_handbook_chunks (
  id            text primary key,                 -- 'HANDBOOK-2026-1:p12:c3' (인용 ID)
  handbook_id   text not null references public.fp_handbook_documents(id) on delete cascade,
  page_start    int  not null,
  page_end      int  not null,
  section_path  text,                             -- '1. 수강신청 안내 > 가. 수강신청 학점'
  kind          text not null check (kind in ('TEXT', 'TABLE')),
  content       text not null,
  embedding     public.vector(1536) not null,
  embed_model   text not null,                    -- 'gemini-embedding-2' (질문도 같은 모델로 임베딩해야 한다)
  created_at    timestamptz not null default now(),
  check (1 <= page_start and page_start <= page_end)
);

create index if not exists fp_handbook_chunks_doc_idx
  on public.fp_handbook_chunks (handbook_id, embed_model);

comment on table public.fp_handbook_documents is
  'Sejong Compass FP: 수강편람 원본 문서 메타 (공개 문서, 개인정보 없음)';
comment on table public.fp_handbook_chunks is
  'Sejong Compass FP: 수강편람 청크와 임베딩 (scripts/load_handbook.py)';

alter table public.fp_handbook_documents enable row level security;
alter table public.fp_handbook_chunks enable row level security;
revoke all on public.fp_handbook_documents from anon, authenticated;
revoke all on public.fp_handbook_chunks from anon, authenticated;
grant select, insert, update, delete on public.fp_handbook_documents to service_role;
grant select, insert, update, delete on public.fp_handbook_chunks to service_role;

-- 질문 임베딩과 코사인 거리가 가까운 청크. 같은 문서·같은 임베딩 모델 청크만 비교한다.
create or replace function public.fp_match_handbook_chunks(
  query_embedding public.vector(1536),
  match_count int,
  doc_id text,
  model text
)
returns table (
  id text,
  page_start int,
  page_end int,
  section_path text,
  kind text,
  content text,
  similarity double precision
)
language sql
stable
set search_path = ''
as $$
  select c.id, c.page_start, c.page_end, c.section_path, c.kind, c.content,
         1 - (c.embedding operator(public.<=>) query_embedding) as similarity
  from public.fp_handbook_chunks c
  where c.handbook_id = doc_id
    and c.embed_model = model
  order by c.embedding operator(public.<=>) query_embedding
  limit least(greatest(match_count, 1), 50);
$$;

revoke execute on function public.fp_match_handbook_chunks(public.vector, int, text, text)
  from public, anon, authenticated;
grant execute on function public.fp_match_handbook_chunks(public.vector, int, text, text)
  to service_role;

insert into public.fp_schema_migrations (version, name)
values ('fp_0003', 'handbook')
on conflict (version) do nothing;

commit;
