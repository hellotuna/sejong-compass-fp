"""교과목 임베딩 입력 글: 과목명(제목) + 개요 + 교과목표.

둘 다 비면 과목명만 쓴다. 입력 글의 해시로 원문이 바뀐 과목만 다시 임베딩한다.
"""

import hashlib
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel


class CourseText(BaseModel):
    course_code: str
    name: str
    body: str  # 개요·교과목표 (없으면 과목명)
    name_only: bool = False

    @property
    def source_hash(self) -> str:
        return hashlib.sha256(f"{self.name}\x1f{self.body}".encode()).hexdigest()


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def course_text(row: Mapping[str, Any]) -> CourseText:
    """`courses` 행(course_code, name, overview, objectives)으로 입력 글을 만든다."""
    name = _clean(row["name"])
    parts = list(dict.fromkeys(p for p in map(_clean, (row["overview"], row["objectives"])) if p))
    return CourseText(
        course_code=row["course_code"],
        name=name,
        body="\n".join(parts) or name,
        name_only=not parts,
    )
