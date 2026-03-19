from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

BASE_DOMAIN = "https://www.msdmanuals.com"
DEFAULT_URL = "https://www.msdmanuals.com/professional/immunology-allergic-disorders"
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "section_article_urls.json"


def normalize_url(url: str) -> str:
    parsed = urlparse(urljoin(BASE_DOMAIN, url))
    cleaned = parsed._replace(fragment="", query="")
    return urlunparse(cleaned)


def clean_text(value: str) -> str:
    return " ".join(value.split()).strip()


def path_depth(path: str) -> int:
    return len([p for p in path.split("/") if p])


def is_article_under_section(url: str, section_url: str) -> bool:
    article = urlparse(normalize_url(url))
    section = urlparse(normalize_url(section_url))

    if article.netloc != section.netloc:
        return False
    if not article.path.startswith(section.path.rstrip("/") + "/"):
        return False

    article_depth = path_depth(article.path)
    section_depth = path_depth(section.path)
    return article_depth >= section_depth + 2


def click_expand_controls(page) -> int:
    selectors = [
        "button[aria-expanded='false']",
        "[role='button'][aria-expanded='false']",
        "button:has-text('+')",
        "[role='button']:has-text('+')",
        "button[aria-label*='Expand' i]",
        "button[title*='Expand' i]",
    ]

    clicked = 0
    seen = set()

    for _ in range(8):
        changed_this_round = 0
        for selector in selectors:
            locator = page.locator(selector)
            count = locator.count()
            for index in range(count):
                handle = locator.nth(index)
                try:
                    if not handle.is_visible(timeout=500):
                        continue
                except Exception:
                    continue

                try:
                    key = handle.evaluate(
                        """
                        el => {
                            const r = el.getBoundingClientRect();
                            return [
                                el.tagName,
                                el.getAttribute('aria-label') || '',
                                el.getAttribute('title') || '',
                                (el.textContent || '').trim(),
                                Math.round(r.x),
                                Math.round(r.y),
                                Math.round(r.width),
                                Math.round(r.height),
                            ].join('|');
                        }
                        """
                    )
                except Exception:
                    continue

                if key in seen:
                    continue

                try:
                    handle.scroll_into_view_if_needed(timeout=1000)
                    handle.click(timeout=1500)
                    seen.add(key)
                    changed_this_round += 1
                    clicked += 1
                    page.wait_for_timeout(250)
                except Exception:
                    continue

        if changed_this_round == 0:
            break

    return clicked


def collect_articles(page, section_url: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[str] = set()

    anchors = page.locator("a[href]")
    count = anchors.count()

    for index in range(count):
        anchor = anchors.nth(index)
        try:
            href = anchor.get_attribute("href")
        except Exception:
            continue
        if not href:
            continue

        url = normalize_url(href)
        if not is_article_under_section(url, section_url):
            continue
        if url in seen:
            continue

        try:
            title = clean_text(anchor.inner_text(timeout=500))
        except Exception:
            title = ""

        if not title:
            try:
                title = clean_text(anchor.get_attribute("title") or "")
            except Exception:
                title = ""

        if not title:
            title = url.rsplit("/", 1)[-1].replace("-", " ").strip()

        seen.add(url)
        records.append({"title": title, "url": url})

    records.sort(key=lambda item: item["url"])
    return records


def extract_with_playwright(section_url: str, headless: bool) -> dict:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 2200},
            locale="en-US",
        )
        page = context.new_page()

        try:
            page.goto(section_url, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(2500)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except PlaywrightTimeoutError:
                pass

            clicked = click_expand_controls(page)
            page.wait_for_timeout(1500)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except PlaywrightTimeoutError:
                pass

            items = collect_articles(page, section_url)
            title = ""
            for selector in ["h1", "main h1", "[data-testid='topic-title']"]:
                locator = page.locator(selector).first
                if locator.count() == 0:
                    continue
                try:
                    title = clean_text(locator.inner_text(timeout=500))
                    if title:
                        break
                except Exception:
                    continue

            return {
                "source": normalize_url(section_url),
                "page_title": title,
                "expanded_controls_clicked": clicked,
                "count": len(items),
                "items": items,
            }
        finally:
            context.close()
            browser.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract article URLs from an MSD Manuals section page by expanding the tree with Playwright."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="MSD section URL")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output JSON file path")
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run browser in headed mode for debugging",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).resolve()

    try:
        payload = extract_with_playwright(args.url, headless=not args.headed)
    except Exception as exc:
        raise SystemExit(f"抓取失败: {exc}") from exc

    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if payload["count"] == 0:
        raise SystemExit(
            "Playwright 已完成页面展开，但仍未提取到文章 URL。请用 --headed 观察真实页面，"
            "并检查展开控件是否不是 button/aria-expanded 模式。"
        )

    print(f"[OK] wrote {output_path}")
    print(f"[INFO] expanded_controls_clicked={payload['expanded_controls_clicked']}")
    print(f"[INFO] article_count={payload['count']}")


if __name__ == "__main__":
    main()
