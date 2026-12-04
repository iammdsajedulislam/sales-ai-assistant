# --- build the React frontend ---
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- API + static files in one image ---
FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/iammdsajedulislam/sales-ai-assistant"
LABEL org.opencontainers.image.description="Sales AI Assistant: AI-powered sales analytics chatbot dashboard"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /app/frontend/dist
COPY sample_data/ /app/sample_data/
RUN useradd --create-home appuser && mkdir -p /data && chown -R appuser /app /data
USER appuser
# Default: SQLite file on the /data volume. Set DATABASE_URL to use PostgreSQL instead.
ENV DATABASE_URL=sqlite:////data/sales_ai.db
# Sales file imported on the first start (empty database). Set SEED_SALES_FILE= (empty) for generated sample data.
ENV SEED_SALES_FILE=/app/sample_data/synthetic_sales_1000_customers.csv
VOLUME ["/data"]
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
