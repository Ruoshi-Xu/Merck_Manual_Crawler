from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from typing import Any


BASE_DIR = Path(__file__).resolve().parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Batch run extract_subsecs_urls.py for every section in sections_urls.json."
    )
    parser.add_argument(
        "--input",
        default=str(BASE_DIR / "sections_urls.json"),
        help="Path to sections_urls.json",
    )
    parser.add_argument(
        "--script",
        default=str(BASE_DIR / "extract_subsecs_urls.py"),
        help="Path to the single-section extractor script",
    )
    parser.add_argument(
        "--output-dir",
        default=str(BASE_DIR / "subsecs"),
        help="Directory to store per-section JSON outputs",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Pass --headed to extract_subsecs_urls.py for debugging",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue processing remaining sections if one section fails",
    )
    return parser.parse_args()


def section_url_to_filename(url: str) -> str:
    """Use the section URL's last path segment as JSON filename."""
    parsed = urlparse(url.strip())
    segment = parsed.path.rstrip("/").split("/")[-1]
    segment = re.sub(r"[^a-zA-Z0-9_-]", "-", segment).strip("-")
    if not segment:
        segment = "untitled"
    return f"{segment}.json"


def load_sections(input_path: Path) -> list[dict[str, Any]]:
    data = json.loads(input_path.read_text(encoding="utf-8"))
    items = data.get("items", [])
    if not isinstance(items, list):
        raise ValueError("sections_urls.json 里的 items 不是列表")
    return items


def run_single_section(
    script_path: Path,
    url: str,
    output_path: Path,
    headed: bool = False,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(script_path),
        "--url",
        url,
        "--output",
        str(output_path),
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


def main() -> None:
    args = parse_args()

    input_path = Path(args.input).resolve()
    script_path = Path(args.script).resolve()
    output_dir = Path(args.output_dir).resolve()

    if not input_path.exists():
        raise SystemExit(f"输入文件不存在: {input_path}")
    if not script_path.exists():
        raise SystemExit(f"脚本不存在: {script_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    items = load_sections(input_path)

    summary: dict[str, Any] = {
        "input": str(input_path),
        "script": str(script_path),
        "output_dir": str(output_dir),
        "total_sections": len(items),
        "success_count": 0,
        "failed_count": 0,
        "results": [],
    }

    for idx, item in enumerate(items, start=1):
        title = str(item.get("title", "")).strip()
        url = str(item.get("url", "")).strip()

        if not title or not url:
            msg = f"第 {idx} 项缺少 title 或 url，已跳过"
            print(f"[SKIP] {msg}")
            summary["failed_count"] += 1
            summary["results"].append(
                {
                    "index": idx,
                    "title": title,
                    "url": url,
                    "status": "skipped",
                    "reason": msg,
                }
            )
            continue

        filename = section_url_to_filename(url)
        output_path = output_dir / filename

        print(f"\n=== [{idx}/{len(items)}] {title} ===")
        print(f"[INFO] url={url}")
        print(f"[INFO] output={output_path}")

        completed = run_single_section(
            script_path=script_path,
            url=url,
            output_path=output_path,
            headed=args.headed,
        )

        result_record = {
            "index": idx,
            "title": title,
            "url": url,
            "output_file": str(output_path),
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
        }

        if completed.returncode == 0:
            print("[OK] success")
            summary["success_count"] += 1
            result_record["status"] = "success"
        else:
            print("[FAIL] failed")
            if completed.stdout:
                print("[STDOUT]")
                print(completed.stdout)
            if completed.stderr:
                print("[STDERR]")
                print(completed.stderr)

            summary["failed_count"] += 1
            result_record["status"] = "failed"

            if not args.continue_on_error:
                summary["results"].append(result_record)
                summary_path = output_dir / "_batch_summary.json"
                summary["results"].append(
                    {
                        "status": "stopped_early",
                        "reason": "遇到失败且未设置 --continue-on-error",
                    }
                )
                summary_path.write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                raise SystemExit(
                    f"批处理在第 {idx} 项失败后停止。汇总已写入: {summary_path}"
                )

        summary["results"].append(result_record)

    summary_path = output_dir / "_batch_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\n===== DONE =====")
    print(f"[INFO] total_sections={summary['total_sections']}")
    print(f"[INFO] success_count={summary['success_count']}")
    print(f"[INFO] failed_count={summary['failed_count']}")
    print(f"[INFO] summary={summary_path}")


if __name__ == "__main__":
    main()