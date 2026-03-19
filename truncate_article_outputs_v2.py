from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any


DEFAULT_SOURCE_DIR = Path("article_outputs_v2")
DEFAULT_TARGET_DIR = Path("artical_outputs_trunc")


def build_flexible_marker_pattern() -> re.Pattern[str]:
    """
    Match the copyright marker with reasonable tolerance for:
    - Copyright / copyright
    - © / &copy; / (c)
    - optional whitespace between tokens
    - optional commas / periods around company/location pieces

    We still anchor on the distinctive Merck copyright sentence so we do not
    over-match unrelated text.
    """
    parts = [
        r"copyright",
        r"(?:\s|&nbsp;|\u00a0)*",
        r"(?:©|&copy;|\(c\))?",
        r"(?:\s|&nbsp;|\u00a0)*",
        r"20\d{2}",
        r"(?:\s|&nbsp;|\u00a0)*",
        r"merck",
        r"(?:\s|&nbsp;|\u00a0)*&(?:\s|&nbsp;|\u00a0)*co\.?",
        r"(?:\s|&nbsp;|\u00a0)*,?",
        r"(?:\s|&nbsp;|\u00a0)*inc\.?",
        r"(?:\s|&nbsp;|\u00a0)*,?",
        r"(?:\s|&nbsp;|\u00a0)*rahway",
        r"(?:\s|&nbsp;|\u00a0)*,?",
        r"(?:\s|&nbsp;|\u00a0)*nj",
        r"(?:\s|&nbsp;|\u00a0)*,?",
        r"(?:\s|&nbsp;|\u00a0)*usa",
        r"(?:\s|&nbsp;|\u00a0)*and",
        r"(?:\s|&nbsp;|\u00a0)*its",
        r"(?:\s|&nbsp;|\u00a0)*affiliates\.?(?:\s|&nbsp;|\u00a0)*",
        r"all(?:\s|&nbsp;|\u00a0)*rights(?:\s|&nbsp;|\u00a0)*reserved\.?",
    ]
    return re.compile("".join(parts), flags=re.IGNORECASE)


MARKER_PATTERN = build_flexible_marker_pattern()


def truncate_after_marker(text: str) -> str:
    if not text:
        return text

    match = MARKER_PATTERN.search(text)
    if not match:
        return text

    kept = text[: match.end()]

    # Keep the original style as much as possible:
    # - remove only trailing paragraphs/content after the marker
    # - collapse excessive trailing blank lines to at most one newline
    if text.endswith("\n"):
        kept = kept.rstrip() + "\n"

    return kept


def truncate_json_value(value: Any) -> Any:
    if isinstance(value, str):
        return truncate_after_marker(value)
    if isinstance(value, list):
        return [truncate_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: truncate_json_value(item) for key, item in value.items()}
    return value


def process_json_file(src: Path, dst: Path) -> None:
    data = json.loads(src.read_text(encoding="utf-8"))
    truncated = truncate_json_value(data)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(truncated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def process_text_file(src: Path, dst: Path) -> None:
    content = src.read_text(encoding="utf-8")
    truncated = truncate_after_marker(content)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(truncated, encoding="utf-8")


def copy_other_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def process_tree(source_dir: Path, target_dir: Path) -> tuple[int, int]:
    processed_files = 0
    changed_files = 0

    for src in sorted(source_dir.rglob("*")):
        rel = src.relative_to(source_dir)
        dst = target_dir / rel

        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
            continue

        processed_files += 1

        if src.suffix.lower() == ".json":
            original = src.read_text(encoding="utf-8")
            data = json.loads(original)
            truncated = truncate_json_value(data)
            rendered = json.dumps(truncated, ensure_ascii=False, indent=2) + "\n"
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(rendered, encoding="utf-8")
            if rendered != original:
                changed_files += 1
            continue

        if src.suffix.lower() in {".md", ".txt", ".html", ".htm"}:
            original = src.read_text(encoding="utf-8")
            truncated = truncate_after_marker(original)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(truncated, encoding="utf-8")
            if truncated != original:
                changed_files += 1
            continue

        copy_other_file(src, dst)

    return processed_files, changed_files


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Copy article_outputs_v2 to artical_outputs_trunc and truncate any text "
            "appearing after the Merck copyright marker."
        )
    )
    parser.add_argument("--source-dir", default=str(DEFAULT_SOURCE_DIR))
    parser.add_argument("--target-dir", default=str(DEFAULT_TARGET_DIR))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    source_dir = Path(args.source_dir).resolve()
    target_dir = Path(args.target_dir).resolve()

    if not source_dir.exists():
        raise FileNotFoundError(f"source dir not found: {source_dir}")
    if not source_dir.is_dir():
        raise NotADirectoryError(f"source dir is not a directory: {source_dir}")

    processed_files, changed_files = process_tree(source_dir, target_dir)
    print(f"[OK] processed_files={processed_files}")
    print(f"[OK] changed_files={changed_files}")
    print(f"[INFO] source_dir={source_dir}")
    print(f"[INFO] target_dir={target_dir}")


if __name__ == "__main__":
    main()