# 개설강좌 학과 코드 점검 — 2026-1

- 전체 분반: 3,155 / 학수번호: 1,101
- `dept_code` 비어 있음: 0
- `departments`에 없는 `dept_code`: 0종
- 같은 `dept_code`에 학과명 여러 개: 0종
- `dept_name` ≠ `departments.name`: 0쌍
- `owner_dept_name` ≠ `dept_name`: 207행

## '데이터사이언스' 관련 분반
| dept_code | dept_name | owner_dept_name | 분반 수 |
|---|---|---|---|
| 3225 | 데이터사이언스학과 | 데이터사이언스학과 | 7 |
| 3516 | 인공지능데이터사이언스학과 | 인공지능데이터사이언스학과 | 41 |
| 9005 | 대양휴머니티칼리지 | 인공지능데이터사이언스학과 | 9 |

## dept_code 비어 있는 행의 학과명
| dept_name | 분반 수 |
|---|---|

## departments에 없는 dept_code
| dept_code | 대표 dept_name | 분반 수 |
|---|---|---|

## dept_name과 departments.name 불일치
| dept_code | offerings.dept_name | departments.name |
|---|---|---|

## 같은 dept_code의 학과명 여러 개
| dept_code | 학과명들 |
|---|---|

## 이수구분 분포
| completion_type | 분반 수 |
|---|---|
| 전공선택 | 1335 |
| 전공필수 | 946 |
| 공통교양필수 | 338 |
| 교양선택 | 222 |
| 전공기초 | 157 |
| 기필 | 90 |
| 균필 | 47 |
| 교직 | 18 |
| ROTC | 2 |
