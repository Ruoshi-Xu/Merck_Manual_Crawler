#!/bin/bash
export HTTP_PROXY=http://127.0.0.1:7897
export HTTPS_PROXY=http://127.0.0.1:7897

set -euo pipefail


python -m playwright install chromium
python extract_subsecs_urls.py --url https://www.msdmanuals.com/professional/neurologic-disorders
