# Merck Manual Crawler

A crawler project for extracting content from the **MSD / Merck Manual Professional** website. It is designed to process the site in a hierarchical workflow — **Sections → Article Lists → Individual Articles** — and batch export structured data in both `JSON` and `Markdown` formats.

The repository currently includes:

- A top-level section crawler
- Scripts for extracting article URLs under each section
- Scripts for extracting full article content
- Batch crawling scripts
- Markdown conversion and post-processing tools
- Sample output directories


## Introduction

This project is used to crawl medical topic content from the MSD Manuals Professional website. The main workflow is divided into three steps:

1. Extract all top-level section URLs
2. Enter each section, expand the page tree structure, and collect all article URLs under that section
3. Visit each article page and extract metadata such as title, authors, revision date, and structured body sections, then save the result as both JSON and Markdown

The repository keeps multiple versions of the article extraction script:


## Requirements

- Python 3.10+
- Linux / macOS / Windows (Linux recommended)
- Working access to `https://www.msdmanuals.com`
- If local network access is restricted, HTTP / HTTPS proxy configuration may be required

## Installation

### 1. Install Python dependencies

    pip install -r requirements.txt

### 2. Install the Playwright browser

    python -m playwright install chromium

## Quick Start

It is recommended to run the project in the following order.

### Step 1: Extract top-level section URLs

    python extract_sections_urls.py

Output file:

- `sections_urls.json`

### Step 2: Extract article URLs for all sections

    python extract_all_subsecs_urls.py \
      --input sections_urls.json \
      --script extract_subsecs_urls.py \
      --output-dir subsecs

Output directory:

- `subsecs/`

Each section will generate its own JSON file.

### Step 3: Batch extract article contents

    python extract_all_json_md.py \
      --input-dir subsecs \
      --script extract_json_md_v3.py \
      --output-dir article_outputs_v2

Output directory:

- `article_outputs_v2/`

Each article usually generates:

- `article_content.json`
- `article_content.md`

### Step 4: Optional post-processing to truncate content after copyright markers

    python truncate_article_outputs_v2.py \
      --source-dir article_outputs_v2 \
      --target-dir artical_outputs_trunc

