#!/usr/bin/env bash
# Starts the app on port 8000 (frontend + API) unless it is already running.
set -euo pipefail
cd "$(dirname "$0")/../backend"
if curl -fs http://127.0.0.1:8000/api/health >/dev/null 2>&1 || pgrep -f "uvicorn app.main:app" >/dev/null; then
  echo "Sales AI Assistant is already running on port 8000."
  exit 0
fi
[ -d ../frontend/dist ] || (cd ../frontend && npm ci --no-audit --no-fund && npm run build)
SECRET_FILE=.codespace_jwt_secret
[ -f "$SECRET_FILE" ] || python -c "import secrets; print(secrets.token_urlsafe(48))" > "$SECRET_FILE"
export JWT_SECRET="$(cat "$SECRET_FILE")"
export DATABASE_URL="${DATABASE_URL:-sqlite:///./sales_ai.db}"
export SEED_SALES_FILE="${SEED_SALES_FILE-../sample_data/synthetic_sales_1000_customers.csv}"
export CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:8000}"
nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > ../app.log 2>&1 &
for _ in $(seq 1 30); do
  curl -fs http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 1
done
echo "Sales AI Assistant is running on port 8000 (log: app.log)."
echo "Log in with admin@company.com / Admin@123 and change the password in Settings."
