from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup, Tag
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential


ROOT_URL = "https://www.msdmanuals.com/professional/health-topics"
BASE_DOMAIN = "https://www.msdmanuals.com"
OUTPUT_FILE = Path(__file__).resolve().parent / "sections_urls.json"
TIMEOUT = httpx.Timeout(connect=15.0, read=30.0, write=30.0, pool=30.0)
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 "
    "MSDSectionsURLExtractor/1.0"
)


def normalize_url(url: str) -> str:
    parsed = urlparse(urljoin(BASE_DOMAIN, url))
    cleaned = parsed._replace(fragment="", query="")
    return urlunparse(cleaned)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((httpx.ConnectTimeout, httpx.ReadTimeout, httpx.NetworkError)),
    reraise=True,
)
def fetch_html(url: str) -> str:
    with httpx.Client(
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": BASE_DOMAIN,
        },
        timeout=TIMEOUT,
        follow_redirects=True,
        trust_env=True,
    ) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.text


def clean_text(value: str) -> str:
    return " ".join(value.split()).strip()


def is_topic_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.netloc == urlparse(BASE_DOMAIN).netloc
        and parsed.path.startswith("/professional/")
        and "/resources" not in parsed.path.lower()
        and "/commentary" not in parsed.path.lower()
        and "/procedures" not in parsed.path.lower()
        and "/quizzes" not in parsed.path.lower()
        and "/consumer" not in parsed.path.lower()
    )


def iter_candidate_section_blocks(soup: BeautifulSoup) -> Iterable[Tag]:
    keywords = {"sections", "section", "medical topics"}

    for heading in soup.find_all(["h1", "h2", "h3", "h4", "span", "div"]):
        text = clean_text(heading.get_text(" ", strip=True)).lower()
        if text not in keywords:
            continue

        parent = heading.parent if isinstance(heading.parent, Tag) else None
        if parent is not None:
            yield parent

        sibling = heading.find_next_sibling()
        while isinstance(sibling, Tag):
            yield sibling
            if sibling.find_all("a", href=True):
                break
            sibling = sibling.find_next_sibling()


def extract_section_links(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    records: list[dict[str, str]] = []
    seen: set[str] = set()

    for block in iter_candidate_section_blocks(soup):
        for link in block.select("a[href]"):
            title = clean_text(link.get_text(" ", strip=True))
            if not title:
                continue
            url = normalize_url(link["href"])
            if not is_topic_url(url):
                continue
            if url in seen:
                continue
            seen.add(url)
            records.append({"title": title, "url": url})

    if records:
        return records

    # Fallback: extract all topic links from the root page cards/lists.
    for link in soup.select("a[href]"):
        title = clean_text(link.get_text(" ", strip=True))
        if not title:
            continue
        url = normalize_url(link["href"])
        if not is_topic_url(url):
            continue
        if url in seen:
            continue
        seen.add(url)
        records.append({"title": title, "url": url})

    return records


def save_records(records: list[dict[str, str]]) -> None:
    payload = {
        "source": ROOT_URL,
        "count": len(records),
        "items": records,
    }
    OUTPUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    try:
        html = fetch_html(ROOT_URL)
    except httpx.ConnectTimeout as exc:
        raise SystemExit(
            "连接目标站点超时。通常不是代码语法问题，而是当前机器到 www.msdmanuals.com 的网络不通、DNS/代理配置异常，"
            "或者目标站点暂时拒绝连接。你可以先在终端手动测试：\n"
            "curl -I https://www.msdmanuals.com/professional/health-topics\n"
            "如果 curl 也超时，说明是网络环境问题。"
        ) from exc
    except httpx.HTTPError as exc:
        raise SystemExit(f"请求页面失败: {exc}") from exc

    records = extract_section_links(html)
    save_records(records)


if __name__ == "__main__":
    main()