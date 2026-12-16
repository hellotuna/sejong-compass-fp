"""제출용 압축파일 생성: 소스 코드 + 개발 산출물.

HEAD에 커밋된 파일만 담는다. git에서 제외된 비밀값·실제 성적표·빌드 결과는 들어갈 수 없다.
실행: uv run python -m scripts.build_submission
"""

import io
import subprocess
import zipfile
from pathlib import Path

ROOT = "sejong-compass-fp"
OUT = Path("data/build/sejong-compass-fp-submission.zip")
# 발표·영상 준비용 문서와 로컬 도구 설정은 제출물이 아니다
EXCLUDE = (".claude/", "docs/ppt-brief.md", "docs/presentation.md", "docs/demo-video.md")
RENAME = {"docs/submission.md": "제출안내.md"}
RENAME_DIR = ("docs/ppt-assets/", "docs/screenshots/")


def target_name(path: str) -> str | None:
    """압축파일 안의 경로. 제외할 파일이면 None."""
    if path.startswith(EXCLUDE):
        return None
    old, new = RENAME_DIR
    return RENAME.get(path) or (new + path[len(old) :] if path.startswith(old) else path)


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def build(out: Path = OUT) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    source = zipfile.ZipFile(io.BytesIO(_git("archive", "--format=zip", "HEAD")))
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in source.infolist():
            name = target_name(info.filename)
            if info.is_dir() or name is None:
                continue
            z.writestr(f"{ROOT}/{name}", source.read(info))
            count += 1
        z.writestr(
            f"{ROOT}/docs/git-history.txt", _git("log", "--format=%ad %h %s", "--date=short")
        )
    return count + 1


if __name__ == "__main__":
    print(f"{OUT}: 파일 {build()}개")
