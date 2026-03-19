from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from tqdm import tqdm


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SUBSECS_DIR = BASE_DIR / "subsecs"
DEFAULT_OUTPUT_DIR = BASE_DIR / "article_outputs"
DEFAULT_SCRIPT_PATH = BASE_DIR / "extract_json_md.py"
MAX_RETRY_ATTEMPTS = 50
RETRY_DELAY_SECONDS = 5.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Batch extract article JSON and Markdown from all subsection URL JSON files."
    )
    parser.add_argument(
        "--input-dir",
        default=str(DEFAULT_SUBSECS_DIR),
        help="Directory containing per-section subsection JSON files",
    )
    parser.add_argument(
        "--script",
        default=str(DEFAULT_SCRIPT_PATH),
        help="Path to the single-article extractor script",
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIR),
        help="Root directory to store extracted article outputs",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Pass --headed to extract_json_md.py for debugging",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue processing remaining articles if one article fails",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=2.0,
        help="Delay between article requests in seconds to avoid hitting the site too quickly",
    )
    return parser.parse_args()


def iter_section_files(input_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in input_dir.glob("*.json")
        if path.name != "_batch_summary.json"
    )


def load_section_items(section_file: Path) -> list[dict[str, Any]]:
    data = json.loads(section_file.read_text(encoding="utf-8"))
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError(f"{section_file} 里的 items 不是列表")
    return items


def clean_text(value: str) -> str:
    return " ".join((value or "").split()).strip()


def slug_to_title(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    slug = unquote(path.split("/")[-1])
    return clean_text(slug.replace("-", " ").title())


def safe_filename(value: str) -> str:
    allowed = []
    for ch in clean_text(value):
        if ch.isalnum() or ch in "._-":
            allowed.append(ch)
        else:
            allowed.append("-")
    name = "".join(allowed).strip("-._")
    while "--" in name:
        name = name.replace("--", "-")
    return name or "article"


def build_article_output_paths(output_root: Path, url: str) -> tuple[Path, Path, Path]:
    slug = safe_filename(urlparse(url).path.rstrip("/").split("/")[-1] or slug_to_title(url))
    article_dir = output_root / slug
    json_path = article_dir / "article_content.json"
    md_path = article_dir / "article_content.md"
    return article_dir, json_path, md_path


def article_already_extracted(output_root: Path, url: str) -> tuple[bool, Path, Path, Path]:
    article_dir, json_path, md_path = build_article_output_paths(output_root, url)
    return article_dir.exists() and json_path.exists() and md_path.exists(), article_dir, json_path, md_path


def run_single_article(
    script_path: Path,
    url: str,
    output_dir: Path,
    headed: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(script_path),
        "--url",
        url,
        "--output-dir",
        str(output_dir),
    ]
    if headed:
        cmd.append("--headed")

    print(f"[RUN] {' '.join(cmd)}")
    return subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        encoding="utf-8",
    )


def run_single_article_with_retries(
    script_path: Path,
    url: str,
    output_dir: Path,
    headed: bool = False,
    max_attempts: int = MAX_RETRY_ATTEMPTS,
    retry_delay_seconds: float = RETRY_DELAY_SECONDS,
) -> tuple[subprocess.CompletedProcess[str], int]:
    last_completed: subprocess.CompletedProcess[str] | None = None

    for attempt in range(1, max_attempts + 1):
        if attempt > 1:
            print(f"[RETRY] 第 {attempt} 次尝试抓取: {url}")

        completed = run_single_article(
            script_path=script_path,
            url=url,
            output_dir=output_dir,
            headed=headed,
        )
        last_completed = completed

        if completed.returncode == 0:
            return completed, attempt

        if attempt < max_attempts:
            print(
                f"[RETRY] 抓取失败，将在 {retry_delay_seconds} 秒后重试 "
                f"({attempt}/{max_attempts})"
            )
            time.sleep(retry_delay_seconds)

    assert last_completed is not None
    return last_completed, max_attempts


def build_summary(output_dir: Path, input_dir: Path, script_path: Path) -> dict[str, Any]:
    return {
        "input_dir": str(input_dir),
        "script": str(script_path),
        "output_dir": str(output_dir),
        "total_sections": 0,
        "total_articles": 0,
        "success_count": 0,
        "failed_count": 0,
        "results": [],
    }


def count_total_articles(section_files: list[Path]) -> int:
    total = 0
    for section_file in section_files:
        total += len(load_section_items(section_file))
    return total


def main() -> None:
    args = parse_args()

    input_dir = Path(args.input_dir).resolve()
    script_path = Path(args.script).resolve()
    output_dir = Path(args.output_dir).resolve()

    if not input_dir.exists():
        raise SystemExit(f"输入目录不存在: {input_dir}")
    if not script_path.exists():
        raise SystemExit(f"脚本不存在: {script_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    section_files = iter_section_files(input_dir)
    summary = build_summary(output_dir=output_dir, input_dir=input_dir, script_path=script_path)
    summary["total_sections"] = len(section_files)
    summary["total_articles"] = count_total_articles(section_files)

    progress = tqdm(
        total=summary["total_articles"],
        desc="Extracting articles",
        unit="article",
        dynamic_ncols=True,
    )

    try:
        for section_index, section_file in enumerate(section_files, start=1):
            section_slug = section_file.stem
            section_output_dir = output_dir / section_slug
            section_output_dir.mkdir(parents=True, exist_ok=True)

            items = load_section_items(section_file)

            print(f"\n===== SECTION [{section_index}/{len(section_files)}] {section_slug} =====")
            print(f"[INFO] input={section_file}")
            print(f"[INFO] output_dir={section_output_dir}")
            print(f"[INFO] article_count={len(items)}")

            for article_index, item in enumerate(items, start=1):
                title = str(item.get("title", "")).strip()
                url = str(item.get("url", "")).strip()

                progress.set_postfix_str(f"section={section_slug} index={article_index}/{len(items)}")

                if not url:
                    msg = f"section={section_slug} 第 {article_index} 项缺少 url，已跳过"
                    print(f"[SKIP] {msg}")
                    summary["failed_count"] += 1
                    summary["results"].append(
                        {
                            "section": section_slug,
                            "article_index": article_index,
                            "title": title,
                            "url": url,
                            "status": "skipped",
                            "reason": msg,
                        }
                    )
                    progress.update(1)
                    continue

                already_done, article_dir, json_path, md_path = article_already_extracted(section_output_dir, url)
                if already_done:
                    msg = f"已存在，跳过: {article_dir}"
                    print(f"[SKIP] {msg}")
                    summary["results"].append(
                        {
                            "section": section_slug,
                            "section_input_file": str(section_file),
                            "article_index": article_index,
                            "title": title,
                            "url": url,
                            "output_dir": str(section_output_dir),
                            "article_dir": str(article_dir),
                            "json_path": str(json_path),
                            "md_path": str(md_path),
                            "status": "skipped_existing",
                            "reason": msg,
                        }
                    )
                    progress.update(1)
                    continue

                print(f"\n--- ARTICLE [{article_index}/{len(items)}] {title or url} ---")
                completed, attempts = run_single_article_with_retries(
                    script_path=script_path,
                    url=url,
                    output_dir=section_output_dir,
                    headed=args.headed,
                )

                result_record = {
                    "section": section_slug,
                    "section_input_file": str(section_file),
                    "article_index": article_index,
                    "title": title,
                    "url": url,
                    "output_dir": str(section_output_dir),
                    "attempts": attempts,
                    "returncode": completed.returncode,
                    "stdout": completed.stdout,
                    "stderr": completed.stderr,
                }

                if completed.returncode == 0:
                    print(f"[OK] success (attempts={attempts})")
                    summary["success_count"] += 1
                    result_record["status"] = "success"
                else:
                    print(f"[FAIL] failed after {attempts} attempts")
                    if completed.stdout:
                        print("[STDOUT]")
                        print(completed.stdout)
                    if completed.stderr:
                        print("[STDERR]")
                        print(completed.stderr)

                    summary["failed_count"] += 1
                    result_record["status"] = "failed"
                    summary["results"].append(result_record)

                    if not args.continue_on_error:
                        summary["results"].append(
                            {
                                "status": "stopped_early",
                                "reason": "遇到失败且未设置 --continue-on-error",
                                "section": section_slug,
                                "article_index": article_index,
                            }
                        )
                        summary_path = output_dir / "_batch_summary.json"
                        summary_path.write_text(
                            json.dumps(summary, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        raise SystemExit(
                            f"批处理在 section={section_slug} 的第 {article_index} 项失败后停止。汇总已写入: {summary_path}"
                        )

                summary["results"].append(result_record)
                progress.update(1)

                if args.delay_seconds > 0:
                    time.sleep(args.delay_seconds)
    finally:
        progress.close()

    summary_path = output_dir / "_batch_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n===== DONE =====")
    print(f"[INFO] total_sections={summary['total_sections']}")
    print(f"[INFO] total_articles={summary['total_articles']}")
    print(f"[INFO] success_count={summary['success_count']}")
    print(f"[INFO] failed_count={summary['failed_count']}")
    print(f"[INFO] summary={summary_path}")


if __name__ == "__main__":
    main()
