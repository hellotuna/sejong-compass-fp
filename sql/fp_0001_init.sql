-- fp_0001_init: 이 서비스(Sejong Compass FP)의 스키마 적용 이력 테이블
--
-- 적용: 사람이 Supabase 대시보드 SQL Editor에서 이 파일 전체를 실행한다. (앱·스크립트는 DDL을 실행하지 않는다)
-- 원칙: 기존(Compass) 객체는 건드리지 않는다. 새 객체는 모두 fp_ 접두사.
--       Compass의 supabase_migrations.schema_migrations에는 기록하지 않는다.
-- 여러 번 실행해도 안전하도록 if not exists / on conflict를 쓴다.

begin;

create table if not exists public.fp_schema_migrations (
  version    text primary key,                 -- 'fp_0001'
  name       text not null,
  applied_at timestamptz not null default now()
);

comment on table public.fp_schema_migrations is
  'Sejong Compass FP: sql/fp_NNNN_*.sql 적용 이력 (Compass 마이그레이션과 별개)';

-- RLS 켜고 정책은 두지 않는다 → anon·authenticated 접근 거부, secret key(service_role)만 접근
alter table public.fp_schema_migrations enable row level security;

-- public 스키마 기본 권한으로 붙는 anon·authenticated grant를 이 fp_ 테이블에서만 회수 (RLS와 이중 방어)
revoke all on public.fp_schema_migrations from anon, authenticated;
-- Data API 노출 설정과 무관하게 service_role 권한을 명시
grant select, insert, update, delete on public.fp_schema_migrations to service_role;

insert into public.fp_schema_migrations (version, name)
values ('fp_0001', 'init')
on conflict (version) do nothing;

commit;
