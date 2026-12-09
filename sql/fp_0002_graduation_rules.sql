-- fp_0002_graduation_rules: 학과 × 입학년도 범위별 졸업요건 규칙
--
-- 적용: 사람이 Supabase SQL Editor에서 실행한다. fp_0001 적용 후.
-- 원본: data/rules/*.json (사람 검수본) → scripts/load_rules.py --apply 로 적재.
-- 기존(Compass) 테이블에 FK를 걸지 않는다(dept_code는 departments.code와 코드로만 연결).

begin;

create table if not exists public.fp_graduation_rules (
  id              text primary key,                 -- 'AIDS-2026'
  dept_code       text not null,                    -- departments.code (수강편람 학과명 기준)
  admission_from  int  not null,
  admission_to    int  not null,
  program_years   int  not null default 4 check (program_years between 4 and 5),  -- 수업연한
  rule            jsonb not null,                   -- core.rules.GraduationRule
  source_pages    int[] not null,                   -- 근거 수강편람 쪽
  handbook_id     text not null,                    -- 'HANDBOOK-2026-1'
  verified_by     text not null,                    -- 사람 검수 표시 (검수 전 규칙은 적재하지 않는다)
  rule_version    text not null,
  created_at      timestamptz not null default now(),
  check (admission_from <= admission_to)
);

create index if not exists fp_graduation_rules_dept_idx
  on public.fp_graduation_rules (dept_code, admission_from, admission_to);

comment on table public.fp_graduation_rules is
  'Sejong Compass FP: 학과·입학년도별 졸업요건 규칙 (data/rules/*.json 사람 검수본)';

alter table public.fp_graduation_rules enable row level security;
revoke all on public.fp_graduation_rules from anon, authenticated;
grant select, insert, update, delete on public.fp_graduation_rules to service_role;

insert into public.fp_schema_migrations (version, name)
values ('fp_0002', 'graduation_rules')
on conflict (version) do nothing;

commit;
