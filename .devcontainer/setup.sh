#!/usr/bin/env bash
# Runs once when the Codespace is created: install dependencies and build the web app.
set -euo pipefail
cd "$(dirname "$0")/.."
pip install --no-cache-dir -r backend/requirements.txt
(cd frontend && npm ci --no-audit --no-fund && npm run build)
