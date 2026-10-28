"""Check local document links, bilingual file parity, and example TOML syntax."""

from pathlib import Path
import re
import sys
import tomllib
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]


def check(root=ROOT):
    errors = []
    for parent in ("docs", "agents", "methods"):
        tracks = [{p.relative_to(root / parent / language) for p in (root / parent / language).rglob("*.md")}
                  for language in ("en", "zh-CN")]
        if tracks[0] != tracks[1]:
            errors.append(f"{parent}: language tracks differ: {tracks[0] ^ tracks[1]}")
    for path in root.rglob("*.md"):
        if any(part.startswith(".") or part in ("state", "workspace", "build", "dist") for part in path.relative_to(root).parts):
            continue
        for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            target = target.strip("<>").split("#", 1)[0]
            if not target or re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                continue
            destination = (path.parent / unquote(target)).resolve()
            if not destination.is_relative_to(root) or not destination.exists():
                errors.append(f"{path.relative_to(root)}: broken link {target}")
    for path in (root / "config").glob("*.toml"):
        try:
            with path.open("rb") as source:
                tomllib.load(source)
        except tomllib.TOMLDecodeError as exc:
            errors.append(f"{path.relative_to(root)}: {exc}")
    return errors


if __name__ == "__main__":
    errors = check()
    print("\n".join(errors) if errors else "Document links, bilingual tracks, and TOML examples are valid.")
    sys.exit(bool(errors))
