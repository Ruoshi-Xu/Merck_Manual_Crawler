#!/bin/bash
export HTTP_PROXY=http://127.0.0.1:7897
export HTTPS_PROXY=http://127.0.0.1:7897

set -euo pipefail

python -m playwright install chromium
python /home/cvip/cbx/merck/extract_all_subsecs_urls.py \
  --input /home/cvip/cbx/merck/sections_urls.json \
  --script /home/cvip/cbx/merck/extract_subsecs_urls.py \
  --output-dir /home/cvip/cbx/merck/subsecs
