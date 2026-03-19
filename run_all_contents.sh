#!/bin/bash
export HTTP_PROXY=http://127.0.0.1:7897
export HTTPS_PROXY=http://127.0.0.1:7897

set -euo pipefail

python -m playwright install chromium
python /home/cvip/cbx/merck/extract_all_json_md.py \
  --input-dir /home/cvip/cbx/merck/subsecs \
  --script /home/cvip/cbx/merck/extract_json_md_v3.py \
  --output-dir /home/cvip/cbx/merck/article_outputs_v2
