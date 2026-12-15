# SQL 적용 안내

이 폴더의 `fp_NNNN_*.sql`은 이 서비스가 Supabase 프로젝트 "Sejong Compass FP"(Compass와 별도)에 만드는 `fp_` 객체의 DDL이다.
**앱·스크립트는 DDL을 실행하지 않는다.** 사람이 대시보드 SQL Editor에서 번호 순서대로 적용한다.

## 규칙
- 새 객체는 모두 `fp_` 접두사(테이블·함수·인덱스·트리거). 기존(Compass) 테이블·함수·뷰·확장·RLS 정책은 변경하지 않는다.
- 새 테이블은 RLS를 켜고 정책을 두지 않는다. anon·authenticated 권한은 회수하고 `service_role`(이 서비스의 secret key)에만 권한을 준다.
- 적용 이력은 `public.fp_schema_migrations`에 남긴다. `supabase_migrations.schema_migrations`에는 기록하지 않는다.
- 파일 끝에서 자기 버전을 `fp_schema_migrations`에 insert한다.

## 적용 순서
| 순서 | 파일 | 내용 | 적용일 |
|---|---|---|---|
| 1 | `fp_0001_init.sql` | `fp_schema_migrations` 생성 | 2026-12-09 |
| 2 | `fp_0002_graduation_rules.sql` | `fp_graduation_rules` 생성 (졸업요건 규칙) | 2026-12-10 |
| 3 | `fp_0003_handbook.sql` | `fp_handbook_documents`·`fp_handbook_chunks`(임베딩) 생성, 검색 함수 `fp_match_handbook_chunks` | 2026-12-16 |
| 4 | `fp_0004_course_embeddings.sql` | `fp_course_embeddings` 생성, 검색 함수 `fp_match_courses` | 2026-12-16 |

## 적용 방법
1. Supabase 대시보드 → SQL Editor → New query
2. 파일 내용 전체를 붙여넣고 Run
3. 아래 확인 쿼리 실행

## 확인 쿼리
```sql
-- 적용 이력
select version, name, applied_at from public.fp_schema_migrations order by version;

-- RLS가 켜져 있는지 (rowsecurity = true)
select tablename, rowsecurity from pg_tables
where schemaname = 'public' and tablename like 'fp\_%' escape '\';

-- 정책이 없는지 (0행이어야 함)
select tablename, policyname from pg_policies
where schemaname = 'public' and tablename like 'fp\_%' escape '\';

-- 권한 (service_role에 SELECT/INSERT/UPDATE/DELETE, anon·authenticated는 없어야 함)
select table_name, grantee, privilege_type from information_schema.role_table_grants
where table_schema = 'public' and table_name like 'fp\_%' escape '\'
order by table_name, grantee, privilege_type;

-- fp_ 함수 실행 권한 (service_role만 true, anon·authenticated는 false여야 함)
select p.proname,
       has_function_privilege('anon', p.oid, 'execute') as anon,
       has_function_privilege('authenticated', p.oid, 'execute') as authenticated,
       has_function_privilege('service_role', p.oid, 'execute') as service_role
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public' and p.proname like 'fp\_%' escape '\';
```

## 적재 확인 (fp_0003 적용 후 `scripts/load_handbook.py --apply`를 실행한 뒤)
```sql
select handbook_id, embed_model, count(*) as chunks, min(vector_dims(embedding)) as dims
from public.fp_handbook_chunks group by 1, 2;
```
