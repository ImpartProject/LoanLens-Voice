#!/usr/bin/env bash
# Local run. Without GEMINI_API_KEY the app starts in offline MOCK mode (rule-based, typed questions).
set -e
cd "$(dirname "$0")/.."
python -m pip install -q -r requirements-dev.txt
python samples/generate_samples.py >/dev/null
exec uvicorn app.main:app --reload --port 8080
