from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


DEFAULT_URL = "https://www.msdmanuals.com/professional/dermatologic-disorders/bullous-diseases/mucous-membrane-pemphigoid"
DEFAULT_OUTPUT_ROOT = Path(__file__).resolve().parent / "out_temp"


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def normalize_space_lines(value: str) -> str:
    lines = [clean_text(line) for line in (value or "").splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def slug_to_title(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    slug = unquote(path.split("/")[-1])
    return clean_text(slug.replace("-", " ").title())


def get_article_slug_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return clean_text(unquote(path.split("/")[-1])).lower()


def get_anchor_title_from_url(url: str) -> str:
    fragment = clean_text(unquote(urlparse(url).fragment or ""))
    return fragment


def safe_filename(value: str) -> str:
    value = clean_text(value)
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", value)
    value = value.strip("-._")
    return value or "article"


def try_dismiss_popups(page) -> None:
    candidates = [
        "button:has-text('Accept')",
        "button:has-text('I Agree')",
        "button:has-text('Agree')",
        "button:has-text('Close')",
        "button[aria-label='Close']",
        "[role='button'][aria-label='Close']",
    ]
    for selector in candidates:
        try:
            locator = page.locator(selector).first
            if locator.count() and locator.is_visible(timeout=500):
                locator.click(timeout=1000)
                page.wait_for_timeout(500)
        except Exception:
            pass


def get_page_title(page, url: str) -> str:
    selectors = [
        "main h1",
        "article h1",
        "h1",
    ]
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            if locator.count():
                text = clean_text(locator.inner_text(timeout=1000))
                if text:
                    return text
        except Exception:
            pass
    return slug_to_title(url)


def get_meta_block_text(page) -> str:
    """
    Grab the visible meta/info area beneath the title.
    This often includes authors, affiliations, and reviewed/modified dates.
    """
    selectors = [
        "main",
        "article",
        "body",
    ]
    title = get_page_title(page, page.url)

    for selector in selectors:
        try:
            root = page.locator(selector).first
            if not root.count():
                continue
            text = root.inner_text(timeout=2000)
            text = normalize_space_lines(text)

            if title and title in text:
                idx = text.find(title)
                snippet = text[idx : idx + 2500]
                return snippet
        except Exception:
            pass
    return ""


def parse_authors_and_dates(meta_text: str) -> tuple[list[str], str, str]:
    authors: list[str] = []
    reviewed_revised = ""
    modified = ""

    for line in meta_text.splitlines():
        line_clean = clean_text(line)
        if not line_clean:
            continue

        if "Reviewed/Revised" in line_clean:
            rr_match = re.search(r"Reviewed/Revised\s+([^|]+)", line_clean, flags=re.I)
            if rr_match:
                reviewed_revised = clean_text(rr_match.group(1))

            mod_match = re.search(r"Modified\s+(.+)$", line_clean, flags=re.I)
            if mod_match:
                modified = clean_text(mod_match.group(1))
            continue

        if any(token in line_clean for token in [" MD", " DO", " MB", " PhD", " Reviewed By "]):
            parts = re.split(r";|Reviewed By", line_clean)
            for part in parts:
                part = clean_text(part)
                if not part or "," not in part:
                    continue
                name = clean_text(part.split(",")[0])
                if 2 <= len(name.split()) <= 6:
                    authors.append(name)

    deduped: list[str] = []
    seen = set()
    for author in authors:
        key = author.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(author)

    return deduped, reviewed_revised, modified


def locate_main_content_root(page):
    """
    Prefer the central content area, not the left chapter navigation.
    """
    candidates = [
        "main",
        "article",
        "div[role='main']",
    ]
    for selector in candidates:
        try:
            locator = page.locator(selector).first
            if locator.count():
                return locator
        except Exception:
            pass
    return page.locator("body").first


# def is_nontransparent_color(css_color: str) -> bool:
#     css_color = clean_text(css_color).lower()
#     if not css_color or css_color == "transparent":
#         return False
#     if css_color == "rgba(0, 0, 0, 0)":
#         return False
#     return True


# def extract_summary_box(root) -> str:
#     """
#     Try to capture the light-blue summary box near the top of the article.
#     Prefer blocks with a visible background, then fall back to the first good short block.
#     """
#     candidates: list[tuple[int, str]] = []

#     try:
#         blocks = root.locator("div, section, aside").all()[:40]
#     except Exception:
#         blocks = []

#     for block in blocks:
#         try:
#             text = clean_text(block.inner_text(timeout=400))
#             if not text:
#                 continue
#             if len(text) < 80 or len(text) > 900:
#                 continue
#             if "Other Topics in This Chapter" in text:
#                 continue
#             if all(token in text for token in ["Diagnosis", "Treatment", "Prognosis", "Key Points"]):
#                 continue
#             if block.locator("h1, h2, h3, h4").count():
#                 continue

#             bg = ""
#             try:
#                 bg = block.evaluate("(node) => window.getComputedStyle(node).backgroundColor")
#             except Exception:
#                 bg = ""

#             score = 1
#             if is_nontransparent_color(bg):
#                 score += 100
#             if len(text) <= 700:
#                 score += 10
#             candidates.append((score, text))
#         except Exception:
#             continue

#     if candidates:
#         candidates.sort(key=lambda item: item[0], reverse=True)
#         return candidates[0][1]

#     try:
#         p = root.locator("p").first
#         if p.count():
#             return clean_text(p.inner_text(timeout=500))
#     except Exception:
#         pass

#     return ""


def is_probable_heading(text: str) -> bool:
    text = clean_text(text)
    if not text or len(text) > 160:
        return False

    bad_prefixes = [
        "View Patient Education",
        "Other Topics in This Chapter",
        "In This Topic",
        "Reviewed/Revised",
        "Modified",
    ]
    if any(text.startswith(prefix) for prefix in bad_prefixes):
        return False

    return True


def normalize_block_text(tag: str, raw_text: str) -> str:
    raw_text = raw_text or ""

    # -------- 新增这块逻辑 --------
    if tag == "TABLE":
        # 表格已经在 JS 里拼好了 Markdown 格式，且带有必要的换行符，直接返回即可
        return raw_text.strip()
    # ------------------------------

    if tag == "UL":
        items = [clean_text(line.lstrip("•- ")) for line in raw_text.splitlines() if clean_text(line)]
        items = [item for item in items if item]
        return "\n".join(f"- {item}" for item in items)

    if tag == "OL":
        raw_items = [clean_text(line) for line in raw_text.splitlines() if clean_text(line)]
        cleaned_items = [re.sub(r"^\d+[.)]\s*", "", item) for item in raw_items]
        return "\n".join(f"{idx}. {item}" for idx, item in enumerate(cleaned_items, start=1))

    return clean_text(raw_text)


def heading_tag_to_level(tag: str) -> int | None:
    match = re.fullmatch(r"H([1-6])", clean_text(tag).upper())
    return int(match.group(1)) if match else None


def extract_content_blocks(root) -> list[dict]:
    """
    Pull a clean, ordered stream of headings and block content.
    We keep heading levels so Markdown output can follow H1/H2/H3 ... hierarchy.

    修复点：
    1. 排除明显是“目录/锚点”的短段落（通常是 p 里只有一个链接）
    2. 返回每个块的链接文本信息，供后续进一步过滤
    """
    js = """
    (root) => {
        const nodes = Array.from(root.querySelectorAll('h1,h2,h3,h4,h5,h6,p,ul,ol,table'));
        let isSidebarContext = false; // 记忆状态，记录我们是否刚刚抓到了一个侧边栏标题

        return nodes.map((node) => {
            let tag = node.tagName.toUpperCase();
            let raw_text_result = node.innerText || '';

            // 1. 防止重复提取 Table 内部的元素
            if (tag !== 'TABLE' && node.closest('table')) return null;

            // 2. 常规可见性检查
            if (tag !== 'TABLE') {
                const text = (node.innerText || '').trim();
                if (!text) return null;
                const style = window.getComputedStyle(node);
                const rect = node.getBoundingClientRect();
                if (style.display === 'none' || style.visibility === 'hidden') return null;
                if (rect.width === 0 || rect.height === 0) return null;
            }

            if (node.closest('nav,[role="navigation"],[role="tablist"],[role="tab"]')) return null;

            // 3. 拦截 H 标签，检查是否是 Sidebar/TableHeader
            if (/^H[1-6]$/.test(tag)) {
                const className = typeof node.className === 'string' ? node.className : '';
                if (className.includes('TableHeader') || className.includes('Figure') || className.includes('Sidebar')) {
                    tag = 'P'; // 降级为段落
                    raw_text_result = `> **${raw_text_result.trim()}**`; // 加上 > 和 加粗
                    isSidebarContext = true; // 激活状态：告诉接下来的 table “你需要变成引用框”
                    return { tag, raw_text: raw_text_result, html: node.outerHTML || '', link_texts: [] };
                } else {
                    isSidebarContext = false; // 遇到正常标题，立刻重置状态，防止误伤
                }
            }

            // 4. 通用导航栏/目录嗅探器 (基于“链接文本密度”防误杀策略)
            if (tag === 'P' || tag === 'UL' || tag === 'OL') {
                const links = Array.from(node.querySelectorAll('a'));
                
                // 策略 4.1：短链接段落过滤 (保留之前的逻辑，处理独立的跳转小按钮)
                if (tag === 'P' && links.length >= 1) {
                    const onlyLinkText = links.map(a => (a.innerText || '').trim()).filter(Boolean).join(' ');
                    const ownText = (node.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (onlyLinkText && ownText === onlyLinkText && ownText.length <= 120) {
                        return null; 
                    }
                }

                // 策略 4.2：核心杀招 —— 链接文本密度分析
                if (links.length >= 2) {
                    // 去除所有空白符，获取真实可视文本的长度
                    const textContent = (node.innerText || '').replace(/\\s+/g, ''); 
                    // 仅提取所有 <a> 标签内部的文本并去除空白
                    const linkContent = links.map(a => (a.innerText || '').replace(/\\s+/g, '')).join(''); 
                    
                    if (textContent.length > 0) {
                        const linkDensity = linkContent.length / textContent.length;
                        
                        // 如果一段文字/列表里，超过 75% 的有效字符全都是超链接，
                        // 说明它本质上就是个导航目录（侧边栏、本页快捷跳转等），直接丢弃！
                        if (linkDensity > 0.75) {
                            return null;
                        }
                    }
                }
            }

            // 5. 根据是否在 Sidebar 上下文中，决定 TABLE 和正文的处理方式
            if (isSidebarContext) {
                if (tag === 'TABLE') {
                    // 【分支 A：这是 H3 下面紧接的那个“起框作用”的表格】
                    // 彻底抛弃 table 标签，提取纯文本，按行加上 `> `
                    const textLines = (node.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                    raw_text_result = textLines.map(l => `> ${l}`).join('\\n> \\n');
                    
                    tag = 'P'; // 把它伪装成段落，让 Python 后端直接拼接到正文
                    isSidebarContext = false; // 这个侧边栏已经处理完毕，安全关闭状态！
                } else if (tag === 'P' || tag === 'UL' || tag === 'OL') {
                    // 如果标题和框之间夹杂了普通的段落，也一并加上 `> `
                    const textLines = raw_text_result.split('\\n').map(l => l.trim()).filter(Boolean);
                    raw_text_result = textLines.map(l => `> ${l}`).join('\\n> \\n');
                }
            } else {
                // 【分支 B：正常的数据表格】
                if (tag === 'TABLE') {
                    let tableMd = '<table>\\n';
                    const caption = node.querySelector('caption');
                    if (caption && caption.innerText.trim()) {
                        tableMd += caption.innerText.trim() + '\\n\\n';
                    }
                    const rows = Array.from(node.querySelectorAll('tr'));
                    let hasData = false;
                    rows.forEach((row, i) => {
                        const cells = Array.from(row.querySelectorAll('th, td'));
                        if (cells.length === 0) return;
                        hasData = true;
                        const rowData = cells.map(c => (c.innerText || '').replace(/\\n|\\r/g, ' ').replace(/\\s+/g, ' ').trim());
                        tableMd += '| ' + rowData.join(' | ') + ' |\\n';
                        if (i === 0) {
                            tableMd += '|' + cells.map(() => '---').join('|') + '|\\n';
                        }
                    });
                    tableMd += '</table>';
                    raw_text_result = tableMd;
                    if (!hasData) return null;
                }
            }

            return {
                tag,
                raw_text: raw_text_result,
                html: node.outerHTML || '',
                link_texts: Array.from(node.querySelectorAll('a'))
                    .map(a => (a.innerText || '').trim())
                    .filter(Boolean)
            };
        }).filter(Boolean);
    }
    """

    try:
        raw_blocks = root.evaluate(js)
    except Exception:
        raw_blocks = []

    blocks: list[dict] = []
    for block in raw_blocks:
        tag = clean_text(block.get("tag", "")).upper()
        raw_text = block.get("raw_text", "")
        text = normalize_block_text(tag, raw_text)
        if not text:
            continue
        blocks.append(
            {
                "tag": tag,
                "text": text,
                "html": block.get("html", ""),
                "link_texts": [clean_text(x) for x in block.get("link_texts", []) if clean_text(x)],
                "heading_level": heading_tag_to_level(tag),
            }
        )
    return blocks


def should_skip_pre_heading_block(text: str, title: str) -> bool:
    text_clean = clean_text(text)
    if not text_clean:
        return True

    bad_phrases = [
        "Other Topics in This Chapter",
        "View Patient Education",
        "Reviewed/Revised",
        "Modified",
        "Diagnosis Treatment Prognosis Key Points",
    ]
    if any(phrase in text_clean for phrase in bad_phrases):
        return True

    if title and text_clean == clean_text(title):
        return True

    # if summary_box:
    #     summary_clean = clean_text(summary_box)
    #     if text_clean in summary_clean or summary_clean in text_clean:
    #         return True

    if any(token in text_clean for token in [" MD", " DO", " PhD", " MB"]) and len(text_clean) < 220:
        return True

    return False


def dedupe_preserve_order(items: list[str]) -> list[str]:
    deduped: list[str] = []
    seen = set()
    for item in items:
        key = clean_text(item).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def get_list_item_set(text: str) -> set[str]:
    """
    把 markdown 列表块拆成 item 集合，用于识别后面重复出现的目录短段落。
    """
    result: set[str] = set()
    for line in text.splitlines():
        line = clean_text(line)
        if not line:
            continue
        line = re.sub(r"^-\s+", "", line)
        line = re.sub(r"^\d+\.\s+", "", line)
        line = clean_text(line)
        if line:
            result.add(line.lower())
    return result


def is_probable_anchor_paragraph(text: str, link_texts: list[str], recent_list_items: set[str]) -> bool:
    """
    判断一个短 p 是否很像“列表项对应的页内跳转目录”：
    - 自身很短
    - 文本与链接文本一致，或就是最近 UL/OL 中的某一项
    """
    text_clean = clean_text(text)
    if not text_clean:
        return False

    if len(text_clean) > 120:
        return False

    text_key = text_clean.lower()
    link_keys = {clean_text(x).lower() for x in link_texts if clean_text(x)}

    if recent_list_items and text_key in recent_list_items:
        return True

    if link_keys and text_key in link_keys:
        return True

    return False


def merge_blocks_preserve_order(collected_blocks: list[dict], new_blocks: list[dict]) -> list[dict]:
    merged = list(collected_blocks)
    
    # 构建已存在元素的集合，去掉了 html
    seen = {
        (
            block.get("tag", ""),
            clean_text(block.get("text", "")).lower(),
        )
        for block in collected_blocks
    }
    
    for block in new_blocks:
        # 生成新元素的 key，同样去掉 html
        key = (
            block.get("tag", ""),
            clean_text(block.get("text", "")).lower(),
        )
        
        if key in seen:
            continue
            
        seen.add(key)
        merged.append(block)
        
    return merged


def scroll_and_collect_same_article_blocks(page, url: str) -> list[dict]:
    original_article_slug = get_article_slug_from_url(url)
    last_safe_url = page.url
    last_height = -1
    stable_rounds = 0
    collected_blocks: list[dict] = []

    for _ in range(30):
        current_article_slug = get_article_slug_from_url(page.url)
        if current_article_slug != original_article_slug:
            break

        root = locate_main_content_root(page)
        collected_blocks = merge_blocks_preserve_order(collected_blocks, extract_content_blocks(root))
        last_safe_url = page.url

        try:
            current_height = page.evaluate("() => document.body.scrollHeight")
        except Exception:
            current_height = last_height

        try:
            page.mouse.wheel(0, 1800)
        except Exception:
            page.evaluate("() => window.scrollBy(0, 1800)")

        page.wait_for_timeout(1500)
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except PlaywrightTimeoutError:
            pass

        current_article_slug = get_article_slug_from_url(page.url)
        if current_article_slug != original_article_slug:
            if get_article_slug_from_url(last_safe_url) == original_article_slug:
                try:
                    page.goto(last_safe_url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1200)
                except Exception:
                    pass
            break

        try:
            new_height = page.evaluate("() => document.body.scrollHeight")
        except Exception:
            new_height = current_height

        if new_height == last_height or new_height == current_height:
            stable_rounds += 1
        else:
            stable_rounds = 0

        last_height = new_height
        if stable_rounds >= 2:
            break

    root = locate_main_content_root(page)
    collected_blocks = merge_blocks_preserve_order(collected_blocks, extract_content_blocks(root))
    return collected_blocks


def extract_general_introduction(
    blocks: list[dict],
    # summary_box: str,
    title: str,
) -> dict | None:
    first_heading_index = next(
        (
            idx
            for idx, block in enumerate(blocks)
            if block["tag"] in {"H2", "H3", "H4", "H5", "H6"} and is_probable_heading(block["text"])
        ),
        None,
    )

    if first_heading_index is None:
        return None

    intro_parts: list[str] = []
    intro_html_parts: list[str] = []
    recent_list_items: set[str] = set()

    for block in blocks[:first_heading_index]:
        # ★ 这里把 "TABLE" 加进去
        if block["tag"] not in {"P", "UL", "OL", "TABLE"}:
            continue

        text = block["text"]

        # if should_skip_pre_heading_block(text, summary_box, title):
        #     continue

        if block["tag"] in {"UL", "OL"}:
            intro_parts.append(text)
            if block.get("html"):
                intro_html_parts.append(block["html"])
            recent_list_items = get_list_item_set(text)
            continue

        if block["tag"] == "P":
            if is_probable_anchor_paragraph(text, block.get("link_texts", []), recent_list_items):
                continue
            recent_list_items = set()

        # TABLE 和通过检查的 P 会走到这里，直接追加进当前的正文列表中
        intro_parts.append(text)
        if block.get("html"):
            intro_html_parts.append(block["html"])

    intro_parts = dedupe_preserve_order(intro_parts)
    intro_text = "\n\n".join(intro_parts).strip()
    intro_html = "\n".join(intro_html_parts).strip()

    if not intro_text:
        return None

    return {
        "heading": "General Introduction",
        "heading_level": 2,
        "content_text": intro_text,
        "content_html": intro_html,
    }


def extract_sections_from_blocks(blocks: list[dict]) -> list[dict]:
    sections: list[dict] = []
    current_heading: str | None = None
    current_heading_level = 2
    current_text_parts: list[str] = []
    current_html_parts: list[str] = []
    recent_list_items: set[str] = set()

    def flush_current() -> None:
        nonlocal current_heading, current_heading_level, current_text_parts, current_html_parts, recent_list_items
        if not current_heading:
            return

        content_parts = dedupe_preserve_order(current_text_parts)
        content_text = "\n\n".join(content_parts).strip()
        content_html = "\n".join(current_html_parts).strip()


        sections.append(
            {
                "heading": current_heading,
                "heading_level": current_heading_level,
                "content_text": content_text,
                "content_html": content_html,
            }
        )

        current_heading = None
        current_heading_level = 2
        current_text_parts = []
        current_html_parts = []
        recent_list_items = set()

    for block in blocks:
        tag = block["tag"]
        text = block["text"]

        if tag in {"H2", "H3", "H4", "H5", "H6"} and is_probable_heading(text):
            flush_current()
            current_heading = text
            current_heading_level = block.get("heading_level") or 2
            continue

        # ★ 这里把 "TABLE" 加进去
        if current_heading and tag in {"P", "UL", "OL", "TABLE"}:
            if "Other Topics in This Chapter" in text:
                continue

            if tag in {"UL", "OL"}:
                current_text_parts.append(text)
                if block.get("html"):
                    current_html_parts.append(block["html"])
                recent_list_items = get_list_item_set(text)
                continue

            if tag == "P":
                if is_probable_anchor_paragraph(text, block.get("link_texts", []), recent_list_items):
                    continue
                recent_list_items = set()

            # TABLE 和通过检查的 P 会走到这里，追加进当前的 section 正文中
            current_text_parts.append(text)
            if block.get("html"):
                current_html_parts.append(block["html"])

    flush_current()
    return sections


def render_text_block_for_markdown(text: str) -> str:
    if not text:
        return ""

    chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", text) if chunk.strip()]
    rendered: list[str] = []
    for chunk in chunks:
        if chunk.startswith("- ") or re.match(r"^\d+\.\s", chunk):
            rendered.append(chunk)
        else:
            rendered.append(chunk)
    return "\n\n".join(rendered)


def should_skip_markdown_section_heading(heading: str) -> bool:
    heading_clean = clean_text(heading).lower()
    if not heading_clean:
        return True

    if heading_clean.endswith(" reference"):
        return True

    return False


def article_to_markdown(payload: dict) -> str:
    lines: list[str] = [f"# {payload['title']}", ""]

    lines.append(f"- Source URL: {payload['url']}")
    if payload.get("title_from_url_slug"):
        lines.append(f"- Title from URL Slug: {payload['title_from_url_slug']}")
    if payload.get("article_slug_from_url"):
        lines.append(f"- Article Title Key From URL: {payload['article_slug_from_url']}")
    if payload.get("anchor_title_from_url"):
        lines.append(f"- Section Anchor From URL: {payload['anchor_title_from_url']}")
    if payload.get("authors"):
        lines.append(f"- Authors: {', '.join(payload['authors'])}")
    if payload.get("reviewed_revised"):
        lines.append(f"- Reviewed/Revised: {payload['reviewed_revised']}")
    if payload.get("modified"):
        lines.append(f"- Modified: {payload['modified']}")
    lines.append("")

    # summary_box = payload.get("summary_box", "")
    # if summary_box:
    #     lines.extend([
    #         "## Summary Box",
    #         "",
    #         render_text_block_for_markdown(summary_box),
    #         "",
    #     ])

    for section in payload.get("sections", []):
        heading = clean_text(section.get("heading", "")) or "Section"
        content_text = section.get("content_text", "")
        heading_level = int(section.get("heading_level") or 2)
        heading_level = max(2, min(6, heading_level))
        # if not content_text:
        #     continue
        if should_skip_markdown_section_heading(heading):
            continue
        lines.extend([
            f"{'#' * heading_level} {heading}",
            "",
            render_text_block_for_markdown(content_text),
            "",
        ])

    return "\n".join(lines).strip() + "\n"


def build_output_paths(output_root: Path, url: str) -> tuple[Path, Path, Path]:
    slug = safe_filename(urlparse(url).path.rstrip("/").split("/")[-1] or slug_to_title(url))
    article_dir = output_root / slug
    article_dir.mkdir(parents=True, exist_ok=True)
    json_path = article_dir / "article_content.json"
    md_path = article_dir / "article_content.md"
    return article_dir, json_path, md_path


def save_outputs(payload: dict, output_root: Path) -> tuple[Path, Path, Path]:
    article_dir, json_path, md_path = build_output_paths(output_root, payload["url"])

    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md_path.write_text(article_to_markdown(payload), encoding="utf-8")
    return article_dir, json_path, md_path


def extract_article(url: str, headless: bool = True) -> dict:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1600, "height": 2200},
            locale="en-US",
        )
        page = context.new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(2500)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except PlaywrightTimeoutError:
                pass

            try_dismiss_popups(page)

            title = get_page_title(page, url)
            meta_text = get_meta_block_text(page)
            authors, reviewed_revised, modified = parse_authors_and_dates(meta_text)

            root = locate_main_content_root(page)
            # summary_box = extract_summary_box(root)
            blocks = scroll_and_collect_same_article_blocks(page, url)
            general_intro = extract_general_introduction(blocks, title)
            sections = extract_sections_from_blocks(blocks)
            if general_intro:
                sections = [general_intro] + sections

            return {
                "url": url,
                "title": title,
                "title_from_url_slug": slug_to_title(url),
                "article_slug_from_url": get_article_slug_from_url(url),
                "anchor_title_from_url": get_anchor_title_from_url(url),
                "authors": authors,
                "reviewed_revised": reviewed_revised,
                "modified": modified,
                # "summary_box": summary_box,
                "sections": sections,
                "section_count": len(sections),
            }
        finally:
            context.close()
            browser.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract one MSD Manual article into structured JSON and Markdown."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Article URL")
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_ROOT),
        help="Root directory used to store the per-article JSON and Markdown files",
    )
    parser.add_argument("--headed", action="store_true", help="Run browser in headed mode")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_root = Path(args.output_dir).resolve()

    payload = extract_article(args.url, headless=not args.headed)
    article_dir, json_path, md_path = save_outputs(payload, output_root)

    print(f"[OK] wrote {json_path}")
    print(f"[OK] wrote {md_path}")
    print(f"[INFO] output_dir={article_dir}")
    print(f"[INFO] title={payload['title']}")
    print(f"[INFO] section_count={payload['section_count']}")


if __name__ == "__main__":
    main()
