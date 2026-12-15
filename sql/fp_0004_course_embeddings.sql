-- fp_0004_course_embeddings: 교과목 개요 임베딩과 관심 분야 검색 함수
--
-- 적용: fp_0001 적용 후. 적재: scripts/load_course_embeddings.py --apply
-- courses는 바꾸지 않고 학수번호(text)로만 연결한다(FK 없음).
-- 임베딩 차원 1536 = core/config.py EMBEDDING_DIM, core/repo.py VECTOR_DIM.
-- 과목이 천여 개라 벡터 인덱스 없이 순차 검색한다.

begin;

create table if not exists public.fp_course_embeddings (
  course_code  text not null,                     -- courses.course_code
  embed_model  text not null,                     -- 질문도 같은 모델로 임베딩해야 한다
  source_hash  text not null,                     -- 임베딩 입력 글의 sha256 (바뀌면 다시 만든다)
  embedding    public.vector(1536) not null,
  created_at   timestamptz not null default now(),
  primary key (course_code, embed_model)
);

comment on table public.fp_course_embeddings is
  'Sejong Compass FP: 교과목 개요·교과목표 임베딩 (scripts/load_course_embeddings.py)';

alter table public.fp_course_embeddings enable row level security;
revoke all on public.fp_course_embeddings from anon, authenticated;
grant select, insert, update, delete on public.fp_course_embeddings to service_role;

-- 관심 분야 임베딩과 가까운 과목. restrict_codes가 있으면 그 학수번호 안에서만 찾는다(빈 배열이면 0행).
create or replace function public.fp_match_courses(
  query_embedding public.vector(1536),
  match_count int,
  model text,
  restrict_codes text[] default null
)
returns table (course_code text, similarity double precision)
language sql
stable
set search_path = ''
as $$
  select c.course_code,
         1 - (c.embedding operator(public.<=>) query_embedding) as similarity
  from public.fp_course_embeddings c
  where c.embed_model = model
    and (restrict_codes is null or c.course_code = any (restrict_codes))
  order by c.embedding operator(public.<=>) query_embedding
  limit least(greatest(match_count, 1), 50);
$$;

revoke execute on function public.fp_match_courses(public.vector, int, text, text[])
  from public, anon, authenticated;
grant execute on function public.fp_match_courses(public.vector, int, text, text[])
  to service_role;

insert into public.fp_schema_migrations (version, name)
values ('fp_0004', 'course_embeddings')
on conflict (version) do nothing;

commit;
