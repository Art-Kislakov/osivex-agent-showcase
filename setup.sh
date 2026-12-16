#!/usr/bin/env bash
# One-time setup on macOS. Run from the project folder:  bash setup.sh
set -euo pipefail

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium

mkdir -p vendor
curl -fsSL -o vendor/axe.min.js https://cdn.jsdelivr.net/npm/axe-core@4.10.3/axe.min.js
echo "axe-core: $(head -c 60 vendor/axe.min.js)"

[ -f .env ] || cp .env.example .env
echo
echo "Done. Put your key into .env, then:"
echo "  source .venv/bin/activate   (run.py reads .env itself)"
echo "  python run.py https://www.w3.org/WAI/demos/bad/before/home.html --org 'W3C BAD demo' --check-only"
