#!/bin/bash
export HTTP_PROXY=http://127.0.0.1:7897
export HTTPS_PROXY=http://127.0.0.1:7897

set -euo pipefail
python extract_sections_urls.py