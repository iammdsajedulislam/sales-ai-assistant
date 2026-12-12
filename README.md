# Sales AI Assistant

[![CI](https://github.com/iammdsajedulislam/sales-ai-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/iammdsajedulislam/sales-ai-assistant/actions/workflows/ci.yml) [![Open in Streamlit](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://sales-ai-assistant.streamlit.app)

**Live demo:** https://sales-ai-assistant.streamlit.app (Streamlit edition, see [Deploy on Streamlit](#deploy-on-streamlit-community-cloud))

An internal sales analytics app with an AI chatbot. Sales staff, managers and management ask questions in plain English ("Who is our top salesperson this month?") and get exact answers from the company's sales database, as text, KPI cards, tables and charts. Each user sees only the data their role allows.

It ships with **fictional sample data**, so you can try every feature before uploading real data.

---

## 1. Features

| Area | What you get |
|---|---|
| **AI Assistant** | ChatGPT-style chat with history, suggested questions and follow-ups that keep context. Every answer shows the reporting period, filters and access scope, plus a "Calculation details" panel. Charts and tables are built by the server from real query results. |
| **Dashboard** | Total sales, today's sales, orders, customers, average order value, monthly target, achievement %, growth vs the same days of last month, top salesperson, top product. Charts: daily trend, monthly trend, salesperson comparison, category mix, top products, team target vs actual. |
| **Sales Reports** | Summary; daily, weekly, monthly and yearly reports; salesperson, product, category, team and customer reports; target vs achievement for salespeople, teams and the whole company. Filter by period, team, salesperson and category, and export to CSV. |
| **Team Performance** | Target, actual, achievement % and pace % for each salesperson and team, with status (target met / on pace / behind pace / below target). |
| **Data Upload** (admin) | Excel or CSV upload for sales and targets, with flexible column matching, a "validate only" dry run, row-level error reports, safe re-uploads (no duplicates), an automatic analysis of each new batch, and upload history. |
| **Users & Targets** (admin) | Manage logins and roles, salespeople, teams and monthly targets. |
| **Settings** | Change password; company name and currency (admin); shows which AI engine is active. |
| **Responsive** | Works on desktop, tablet and mobile (collapsible sidebar and chat history). |

### Roles

| Role | Can see | Can do |
|---|---|---|
| **Admin** | All data | Upload data, manage users, teams, salespeople and targets, view all reports |
| **Manager** | Their own team's sales, salespeople and targets | Compare salespeople, analyse the team, run team reports |
| **Salesperson** | Their own sales and targets only | View own performance, targets and history; ask about own sales |

Permissions are enforced on the **server** in one place (`backend/app/scope.py`). Every query (dashboard, reports, chatbot tools) is filtered by the logged-in user's scope. A request for data outside that scope (for example a manager asking about another team) returns a clear "you do not have permission" message rather than an empty result.

---

## 2. Architecture

```
┌──────────────── Browser (React + Vite + Tailwind + Recharts) ───────────────┐
│ Dashboard · AI Chat · Reports · Team · Data Upload · Users · Settings       │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ JSON over HTTPS, JWT bearer token
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ FastAPI backend                                                             │
│  routers/       auth · analytics (dashboard/reports/performance) · chat ·    │
│                 data (upload) · admin (users/teams/targets/settings)         │
│  scope.py       role-based row filter applied to EVERY query                │
│  services/      analytics.py  ← single source of truth for all numbers      │
│                 importer.py   ← Excel/CSV validation & import (pandas)       │
│                 seed.py       ← sample data                                 │
│  ai/            agent.py   ← Claude tool-use loop                           │
│                 tools.py   ← tool definitions + server-side chart builder   │
│                 rules.py   ← built-in engine (no API key / API outage)       │
│                 service.py ← picks the engine, stores the conversation      │
└───────────────┬───────────────────────────────────────┬─────────────────────┘
                │ SQLAlchemy                            │ HTTPS (Anthropic SDK)
        ┌───────▼────────┐                     ┌────────▼─────────┐
        │ PostgreSQL     │                     │ Claude API       │
        │ (SQLite in dev)│                     │ claude-opus-5-5  │
        └────────────────┘                     └──────────────────┘
```

### How the chatbot stays accurate

1. Claude **never writes SQL and never sees raw tables**. It gets seven tools: data overview, sales summary, breakdown/trend, compare periods, target achievement, forecast, and show visual.
2. Each tool calls `services/analytics.py` with the **user's role scope**. Names are resolved against the database: unknown names return "not found, did you mean…", ambiguous names ask for clarification, and names outside the user's permission return "no permission".
3. Tool results carry the resolved period, filters, scope, data availability and calculation notes. "No data for this period" is stated explicitly, together with the date range the data does cover.
4. Charts and tables are **built by the server from the stored tool result**. Claude only picks which result to show and how, so a chart cannot contain an invented number.
5. The system prompt requires every number to come from a tool result, a clarifying question when a request is ambiguous, and forecasts to be labelled as estimates.
6. Follow-up questions work because the full Claude message history of each conversation is stored and replayed.

If no `ANTHROPIC_API_KEY` is set, or the Claude API is unreachable, a **built-in rule engine** answers the common questions with the same analytics functions and visuals. It asks you to rephrase when it doesn't understand, and never guesses.

### Calculation definitions

| Metric | Definition |
|---|---|
| Revenue / sales | Sum of `amount`, the net line amount after discount |
| Orders | Distinct `order_id` |
| Customers | Distinct customers with at least one sale |
| Average order value | Revenue ÷ orders |
| Growth % | (current − previous) ÷ previous × 100 |
| Achievement % | Actual ÷ target × 100. Targets are monthly; a period's target is the sum of the months it overlaps |
| Pace % | Actual ÷ (target × share of the period elapsed) × 100, for periods still in progress |
| Team target | The team-level target if one is set, otherwise the sum of its members' targets |
| Forecast | Current month: run rate (sales to date ÷ days elapsed × days in month). Later months: a linear trend over up to 12 full months, with an approximate 95% band |
| "This month" | From the 1st to today. Comparisons with last month also include a like-for-like comparison over the same days |

---

## 3. Database schema

| Table | Purpose | Key columns |
|---|---|---|
| `teams` | Sales teams | `name` (unique), `region` |
| `salespeople` | Sales team members (with or without a login) | `name` (unique), `email`, `team_id`, `is_active` |
| `products` | Product catalogue | `sku` (unique), `name`, `category`, `unit_price` |
| `customers` | Customers | `name` (unique), `city`, `segment` |
| `sales` | **Fact table**, one row per order line | `order_id`, `sale_date`, `salesperson_id`, `team_id` (team at time of sale), `customer_id`, `product_id`, `quantity`, `unit_price`, `discount`, `amount`, `upload_id`; unique on (`order_id`, `product_id`) |
| `targets` | Monthly targets | `month` (1st of month), `salesperson_id` **or** `team_id`, `amount` |
| `users` | Logins | `email`, `hashed_password` (bcrypt), `role` (admin / manager / salesperson), `team_id` (managers), `salesperson_id` (salespeople), `is_active` |
| `uploads` | Import audit | file, counts, row errors, automatic insights |
| `conversations`, `chat_messages` | Chat history | Claude message history, answer text, visuals, context |
| `app_settings` | Company name, currency | key / value |

Indexes cover the common access patterns: (`sale_date`, `salesperson_id`), (`sale_date`, `team_id`), plus the foreign keys.

---

## 4. Quick start (local)

Requirements: Python 3.11+ and Node 20+.

```bash
cd backend
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Edit `.env`: set `JWT_SECRET`, and `ANTHROPIC_API_KEY` if you want Claude. Then start the API:

```bash
uvicorn app.main:app --reload --port 8000
```

In a second terminal, start the frontend:

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:5173. On first start the database is created and loaded with sample data. Demo logins (also offered as buttons on the login page):

| Role | Email | Password |
|---|---|---|
| Admin | `admin@company.com` | `Admin@123` (from `ADMIN_PASSWORD`) |
| Manager (Dhaka team) | `manager.dhaka@company.com` | `Demo@123` |
| Manager (Chattogram) | `manager.chattogram@company.com` | `Demo@123` |
| Salesperson | `rahim.ahmed@company.com` | `Demo@123` |
| Salesperson | `imran.kabir@company.com`, `sabbir.rahman@company.com` | `Demo@123` |

Change these passwords, or clear the sample data, before real use.

### Getting a Claude API key

Create a key in the Claude Console (https://platform.claude.com) and set `ANTHROPIC_API_KEY` in `backend/.env`. The chat page header shows **Claude AI** when it's active and **Built-in engine** otherwise.

### Run the tests

```bash
cd backend && python -m pytest -q
```

40 tests cover: every metric checked against an independent pandas calculation; period handling; role scoping and access denial (analytics, API and chat); Excel/CSV validation, rejection reporting and duplicate-safe re-upload; target import and edits; user management; and the Claude tool loop (using a scripted fake client: tool calls, scoped results, visuals, history replay, refusals, API-error fallback, round limits).

---

## 5. Using your real data

1. Sign in as admin and go to **Data Upload**.
2. Optional: **Clear all data** to remove the sample data (this keeps admin accounts).
3. Download the **Template**, or upload your own export. Column names are matched flexibly (for example `Invoice No`, `Sales Rep`, `Client`, `Item`, `Qty`, `Total`).
   - Required: Date, Order ID, Salesperson, Customer, Product, and Amount (or Quantity + Unit Price).
   - Optional: Team, SKU, Category, Discount, Customer City, Customer Segment.
4. Click **Validate only** to see the column mapping and any row errors, then **Import**.
5. Upload **targets** (Month, Salesperson or Team, Target), or set them in **Users & Targets → Targets**.
6. Create logins in **Users & Targets → Users**: managers are linked to a team, and salespeople to their salesperson profile (the name used in the sales file).

Two ready-made files in `sample_data/` let you try the upload flow. `sample_sales_upload.csv` has 40 valid rows and 2 rows that are rejected on purpose; `sample_targets_upload.csv` has 2 target rows.

Rules the importer follows: rows with missing required values, unreadable dates or negative numbers are rejected with their row number, and the other rows still import. Lines already in the database (same Order ID + Product) are skipped, so uploading the same file twice never double-counts. Unknown teams, salespeople, products and customers are created automatically.

### Connecting a database or CRM later

All writes go through `services/importer.py` (`import_sales`, `import_targets`), which takes a pandas DataFrame. To sync from a CRM or ERP, write a small job that pulls new records into a DataFrame with the same columns and calls `import_sales(db, df)` on a schedule (cron, Celery, or a cloud scheduler). Deduplication makes repeated syncs safe. Nothing else changes: the dashboard, reports and chatbot read the same tables.

---

## 6. Environment variables (`backend/.env`)

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./sales_ai.db` | Use `postgresql+psycopg://user:pass@host:5432/db` in production |
| `JWT_SECRET` | `change-me-in-production` | **Required in production.** A long random string |
| `JWT_EXPIRE_MINUTES` | `720` | Login session length |
| `CORS_ORIGINS` | `http://localhost:5173,...` | Allowed browser origins (comma-separated) |
| `ANTHROPIC_API_KEY` | *(empty)* | Enables Claude. Without it the built-in engine is used |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Claude model ID |
| `CLAUDE_EFFORT` | `medium` | `low`, `medium` or `high`: reasoning depth versus speed and cost |
| `CLAUDE_MAX_TOOL_ROUNDS` | `8` | Safety cap on tool calls per question |
| `AI_MODE` | `auto` | `auto` (Claude if a key is set) or `rules` (never call Claude) |
| `SEED_SAMPLE_DATA` | `true` | Load sample data on the first start (empty database only) |
| `SEED_SALES_FILE` | Docker: `/app/sample_data/synthetic_sales_1000_customers.csv` | CSV/Excel sales file imported on the first start instead of the generated sample data. It is recorded under Data Upload like any upload |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@company.com` / `Admin@123` | First admin account |
| `DEFAULT_CURRENCY` | `BDT` | Currency code shown with amounts (editable in Settings) |
| `MAX_UPLOAD_MB` | `25` | Upload size limit |

The Claude integration also sends `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`). If the model's safety classifier declines a request, the API retries it on a fallback model within the same call. The integration uses adaptive thinking (on by default for this model), and the system prompt is cached to reduce cost.

---

## 7. Deployment

### Deploy on Streamlit Community Cloud

**Live app: https://sales-ai-assistant.streamlit.app**

`streamlit_app/` holds a one-file Streamlit edition of the app. It has the AI chat, the dashboard and Excel/CSV upload, with no database and no login, and it starts with fictional sample data. Uploaded files stay in the visitor's session and are not saved.

To deploy your own copy (free):

1. Sign in at [share.streamlit.io](https://share.streamlit.io) with GitHub.
2. Click **Create app → Deploy a public app from GitHub**, or open this prefilled link:
   [Deploy this repo](https://share.streamlit.io/deploy?repository=iammdsajedulislam/sales-ai-assistant&branch=main&mainModule=streamlit_app/streamlit_app.py)
3. Check the settings: repository `iammdsajedulislam/sales-ai-assistant`, branch `main`, main file `streamlit_app/streamlit_app.py`. Set **App URL** to `sales-ai-assistant`.
4. Under **Advanced settings → Secrets**, add your Claude key so the chat works:
   ```toml
   ANTHROPIC_API_KEY = "sk-ant-..."
   # optional: CLAUDE_MODEL = "claude-sonnet-5-5"
   ```
5. Click **Deploy**. The first start takes 2–3 minutes. Every push to `main` redeploys automatically.

Without the key the Dashboard and Data tabs still work, and the Ask tab shows how to turn the AI on. A Streamlit app goes to sleep after a few days without visitors; anyone who opens the link can wake it with one click.

Run it locally: `pip install -r streamlit_app/requirements.txt`, then `streamlit run streamlit_app/streamlit_app.py`.

### Run it on GitHub (Codespaces, no install)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/iammdsajedulislam/sales-ai-assistant?quickstart=1)

1. Click the button above (or **Code → Codespaces → Create codespace on main** on the repository page).
2. Wait 2-4 minutes the first time while it installs and builds. The app then starts by itself and opens in a new browser tab.
   If no tab opens, go to the **Ports** tab at the bottom, and click the globe icon next to port **8000**.
3. Log in with `admin@company.com` / `Admin@123`, then change the password in **Settings**.

On first start the app imports `sample_data/synthetic_sales_1000_customers.csv`. Add more files under **Data Upload**.
For Claude-powered answers, add a Codespaces secret named `ANTHROPIC_API_KEY`
(GitHub → Settings → Codespaces → Secrets, allowed for this repository) and restart the codespace;
without it the built-in answer engine is used.
The link is private to you: only you (signed in to GitHub) can open it, unless you set port 8000 to **Public** in the Ports tab.
A codespace stops after 30 minutes without use and keeps its data; open it again from **Code → Codespaces**.
Codespaces is free up to a monthly allowance of hours on personal GitHub accounts.

### Ready-made Docker image (fastest)

Every push to `main` publishes an image to GitHub Container Registry:
`ghcr.io/iammdsajedulislam/sales-ai-assistant:latest`.

The repository is private, so the image is too. Log in once with a GitHub personal access token that has the `read:packages` scope:

```bash
echo YOUR_GITHUB_TOKEN | docker login ghcr.io -u iammdsajedulislam --password-stdin
```

Run it. The data is stored in the `sales-ai-data` volume (SQLite), and sample data loads on the first start:

```bash
docker run -d --name sales-ai -p 8000:8000 -v sales-ai-data:/data -e JWT_SECRET=replace-with-a-long-random-string -e ANTHROPIC_API_KEY=your-claude-key -e ADMIN_PASSWORD=choose-a-strong-password ghcr.io/iammdsajedulislam/sales-ai-assistant:latest
```

The chatbot is then at `http://<server>:8000/chat`. To update, run `docker pull` on the image, then remove and re-run the container; the data volume is kept. For PostgreSQL, add `-e DATABASE_URL=postgresql+psycopg://user:pass@host:5432/sales_ai`.

### Docker Compose with PostgreSQL

The root `Dockerfile` builds the React app and serves it from the FastAPI container, so a single service on port 8000 runs everything. `docker-compose.yml` adds PostgreSQL.

```bash
cp .env.example .env
```

Edit `.env`: set `JWT_SECRET`, `POSTGRES_PASSWORD` and `ANTHROPIC_API_KEY`. Then:

```bash
docker compose up -d --build
```

Open http://localhost:8000. Put it behind your HTTPS reverse proxy (nginx, Traefik, a cloud load balancer) for real use.

### Without Docker

1. Build the frontend: `cd frontend && npm ci && npm run build`. FastAPI serves `frontend/dist` automatically when it exists.
2. Run the API with several workers: `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --proxy-headers`.
3. Point `DATABASE_URL` at PostgreSQL, and set `JWT_SECRET` and `ANTHROPIC_API_KEY`.

### Production checklist

- [ ] Set a long random `JWT_SECRET` and change `ADMIN_PASSWORD`.
- [ ] Use PostgreSQL and schedule backups.
- [ ] Serve over HTTPS only.
- [ ] Set `SEED_SAMPLE_DATA=false`, and clear the sample data before loading real data.
- [ ] Restrict `CORS_ORIGINS` to your domain.
- [ ] Keep `ANTHROPIC_API_KEY` in your secret manager, not in git.
- [ ] Optional hardening: rate-limit `/api/auth/login` at the proxy; use Alembic migrations for schema changes (tables are currently created on startup).

---

## 8. Project layout

```
sales-ai-assistant/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app, startup, static SPA serving
│   │   ├── config.py          settings from env / .env
│   │   ├── models.py          SQLAlchemy schema
│   │   ├── scope.py           role-based data scope
│   │   ├── security.py        bcrypt + JWT
│   │   ├── routers/           auth, analytics, chat, data, admin
│   │   ├── services/          analytics, importer, seed, settings_store
│   │   └── ai/                agent (Claude), tools, rules (fallback), service
│   ├── tests/                 pytest suite
│   └── requirements.txt
├── frontend/                  React + TypeScript + Tailwind + Recharts
├── sample_data/               example upload files
├── streamlit_app/             one-file Streamlit edition (Streamlit Community Cloud)
├── Dockerfile
└── docker-compose.yml
```
