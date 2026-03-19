import json
import re
from pathlib import Path
from bs4 import BeautifulSoup
from markdownify import markdownify as md


def slugify(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[-\s]+", "-", text)
    return text or "output"


def clean_html(html: str) -> str:
    """
    清洗 HTML，去掉重复/无意义节点，尽量保留结构语义。
    """
    soup = BeautifulSoup(html, "html.parser")

    # 1) 删除脚本/样式
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    # 2) 删除这类“仅供 schema / 下载”的重复文本
    # 你给的 HTML 里 onlySchema / skipDownload 经常导致内容重复
    for tag in soup.select(".TopicPara_onlySchema__TAgrG, .skipDownload, .onlySchema"):
        tag.decompose()

    # 3) 删除空标签
    for tag in soup.find_all():
        if tag.name in ["span", "div"] and not tag.get_text(strip=True) and not tag.find():
            tag.decompose()

    # 4) 对纯包裹型 span/div 做 unwrap，减少噪音，但保留语义标签
    # 不动 a / p / li / ul / ol / i / em / strong / h1-h6 等
    unwrap_names = {"span", "div"}
    for tag in soup.find_all(unwrap_names):
        # 如果这个标签只是包一层，没有独立语义，就展开
        tag.unwrap()

    return str(soup)


def html_to_markdown(html: str) -> str:
    cleaned = clean_html(html)

    markdown = md(
        cleaned,
        heading_style="ATX",   # # ## ### 风格
        bullets="-",
        strip=["img"],         # 这里先忽略图片
    )

    # 清理多余空行
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    markdown = markdown.strip()

    # 去掉非常常见的多余空白
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)

    return markdown


def build_markdown(doc: dict) -> str:
    parts = []

    # 标题
    title = doc.get("title", "").strip() or "Untitled"
    parts.append(f"# {title}")

    # 基本信息
    meta_lines = []
    if doc.get("url"):
        meta_lines.append(f"- Source: {doc['url']}")
    if doc.get("title_from_url_slug"):
        meta_lines.append(f"- Slug Title: {doc['title_from_url_slug']}")
    if doc.get("authors"):
        meta_lines.append(f"- Authors: {', '.join(doc['authors'])}")
    if doc.get("reviewed_revised"):
        meta_lines.append(f"- Reviewed/Revised: {doc['reviewed_revised']}")
    if doc.get("modified"):
        meta_lines.append(f"- Modified: {doc['modified']}")

    if meta_lines:
        parts.append("\n## Metadata\n")
        parts.extend(meta_lines)

    # Summary box
    summary_box = (doc.get("summary_box") or "").strip()
    if summary_box:
        parts.append("\n## Summary Box\n")
        parts.append(summary_box)

    # Sections
    sections = doc.get("sections", [])
    if sections:
        for section in sections:
            heading = (section.get("heading") or "").strip()
            content_html = section.get("content_html") or ""
            content_md = html_to_markdown(content_html)

            if heading:
                parts.append(f"\n## {heading}\n")
            else:
                parts.append("\n## Section\n")

            if content_md:
                parts.append(content_md)
            else:
                # 兜底：万一 html 为空，再退回 content_text
                fallback = (section.get("content_text") or "").strip()
                if fallback:
                    parts.append(fallback)

    # Key points
    key_points = doc.get("key_points", [])
    if key_points:
        parts.append("\n## Key Points\n")
        for kp in key_points:
            kp = kp.strip()
            if kp:
                parts.append(f"- {kp}")

    return "\n\n".join(part for part in parts if part and part.strip()) + "\n"


def convert_json_file_to_md(json_path: str, output_dir: str = ".") -> Path:
    json_path = Path(json_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(json_path, "r", encoding="utf-8") as f:
        doc = json.load(f)

    markdown = build_markdown(doc)

    filename = slugify(doc.get("title") or doc.get("title_from_url_slug") or json_path.stem) + ".md"
    out_path = output_dir / filename

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(markdown)

    return out_path


if __name__ == "__main__":
    # 示例：
    # python convert_to_md.py mucous_membrane_pemphigoid.json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python convert_to_md.py <input.json> [output_dir]")
        raise SystemExit(1)

    input_json = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "output_md"

    out_file = convert_json_file_to_md(input_json, output_dir)
    print(f"Markdown written to: {out_file}")