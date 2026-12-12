"""Sales AI Assistant - Streamlit edition.

A single-file version of the app for Streamlit Community Cloud: no database and no login.
Load an Excel/CSV sales file (or the fictional sample), see the dashboard, and ask
questions in plain English. Claude answers only through the calculation tools below,
so every number comes from the loaded rows.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Sales AI Assistant", page_icon="📊", layout="wide")

TODAY = dt.date.today()

# ---------------------------------------------------------------- columns
COLS = [
    ("date", "Date", True, ["sale date", "order date", "invoice date", "transaction date", "date of sale"]),
    ("order", "Order ID", True, ["order", "order no", "order number", "invoice", "invoice no", "invoice id", "bill no", "order id"]),
    ("salesperson", "Salesperson", True, ["sales person", "sales rep", "rep", "agent", "employee", "seller", "sales executive", "salesperson email"]),
    ("team", "Team", False, ["region", "division", "zone", "branch", "area"]),
    ("customer", "Customer", True, ["client", "customer name", "buyer", "account"]),
    ("product", "Product", True, ["item", "product name", "sku name", "description"]),
    ("category", "Category", False, ["product category", "group", "product group"]),
    ("qty", "Quantity", False, ["qty", "units", "unit sold", "units sold", "pcs"]),
    ("price", "Unit Price", False, ["price", "rate", "unit rate", "mrp"]),
    ("discount", "Discount", False, ["disc", "discount amount"]),
    ("amount", "Amount", False, ["net amount", "total", "sales", "revenue", "value", "sales amount", "net sales", "total amount"]),
]
TEMPLATE = (
    "Date,Order ID,Salesperson,Team,Customer,Product,Category,Quantity,Unit Price,Discount,Amount\n"
    "2026-12-01,INV-1001,Rahim Ahmed,Dhaka,Padma Traders,WiFi 6 Access Point,Networking,2,18500,0,37000\n"
)


def _norm(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-.]+", " ", str(s).lower())).strip()


def _to_num(s: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float)
    cleaned = s.astype(str).str.replace(r"[,\s]|BDT|Tk|৳|\$", "", regex=True, flags=re.I)
    cleaned = cleaned.replace({"": None, "nan": None, "None": None})
    return pd.to_numeric(cleaned, errors="coerce")


def _to_date(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.normalize()
    if pd.api.types.is_numeric_dtype(s):  # Excel serial dates
        return pd.to_datetime(s, unit="D", origin="1899-12-30", errors="coerce")
    txt = s.astype(str).str.strip()
    iso = pd.to_datetime(txt, format="%Y-%m-%d", errors="coerce")
    rest = pd.to_datetime(txt[iso.isna()], dayfirst=True, errors="coerce", format="mixed")
    return iso.fillna(rest).dt.normalize()


def import_frame(raw: pd.DataFrame) -> tuple[pd.DataFrame | None, list[str], dict]:
    """Map the file's columns, clean the rows. Returns (rows, problems, column map)."""
    raw = raw.dropna(how="all")
    mapping: dict[str, str] = {}
    for h in raw.columns:
        n = _norm(h)
        for key, label, _req, alts in COLS:
            if key not in mapping and (n == _norm(label) or n in alts):
                mapping[key] = h
                break
    missing = [label for key, label, req, _ in COLS if req and key not in mapping]
    if "amount" not in mapping and not ("qty" in mapping and "price" in mapping):
        missing.append("Amount (or Quantity + Unit Price)")
    if missing:
        return None, [f"Missing columns: {', '.join(missing)}. Found: {', '.join(map(str, raw.columns))}."], mapping

    g = lambda k: raw[mapping[k]] if k in mapping else pd.Series([None] * len(raw), index=raw.index)
    df = pd.DataFrame({
        "date": _to_date(g("date")),
        "order": g("order").astype(str).str.strip(),
        "salesperson": g("salesperson").astype(str).str.strip(),
        "team": g("team").fillna("").astype(str).str.strip().replace("", "Unassigned"),
        "customer": g("customer").astype(str).str.strip(),
        "product": g("product").astype(str).str.strip(),
        "category": g("category").fillna("").astype(str).str.strip().replace("", "Uncategorised"),
        "qty": _to_num(g("qty")).fillna(1) if "qty" in mapping else 1.0,
    })
    amount = _to_num(g("amount")) if "amount" in mapping else pd.Series([float("nan")] * len(raw), index=raw.index)
    if "qty" in mapping and "price" in mapping:
        calc = _to_num(g("qty")) * _to_num(g("price")) - _to_num(g("discount")).fillna(0)
        amount = amount.fillna(calc)
    df["amount"] = amount.round(2)
    df.loc[df["team"].isin(["nan", "None"]), "team"] = "Unassigned"
    df.loc[df["category"].isin(["nan", "None"]), "category"] = "Uncategorised"

    problems = []
    bad = df["date"].isna() | df["amount"].isna()
    for c in ["order", "salesperson", "customer", "product"]:
        bad |= df[c].isin(["", "nan", "None"])
    for idx in df.index[bad][:20]:
        r = df.loc[idx]
        why = [w for w, cond in [
            ("date not readable", pd.isna(r["date"])), ("amount missing or not a number", pd.isna(r["amount"])),
            ("salesperson empty", r["salesperson"] in ("", "nan")), ("customer empty", r["customer"] in ("", "nan")),
            ("product empty", r["product"] in ("", "nan")), ("order ID empty", r["order"] in ("", "nan")),
        ] if cond]
        problems.append(f"Row {idx + 2}: {'; '.join(why)}")
    if bad.sum() > 20:
        problems.append(f"... and {int(bad.sum()) - 20} more rows skipped.")
    df = df[~bad].reset_index(drop=True)
    if df.empty:
        return None, ["No valid rows were found."] + problems, mapping
    return df, problems, mapping


# ---------------------------------------------------------------- sample data (fictional)
@st.cache_data
def sample(today: dt.date) -> pd.DataFrame:
    s = 7

    def r():
        nonlocal s
        s = (s * 16807) % 2147483647
        return s / 2147483647

    teams = {"Dhaka": ["Rahim Ahmed", "Nusrat Jahan", "Tanvir Hossain", "Imran Kabir"],
             "Chattogram": ["Sabbir Rahman", "Mithila Chowdhury", "Arif Uddin"],
             "Sylhet": ["Kamal Hasan", "Ayesha Siddiqa"],
             "Khulna": ["Rubel Mia", "Tania Parvin", "Shakil Ahmed"]}
    skill = [1.35, 1.2, 0.95, 0.7, 1.25, 0.9, 0.8, 1.1, 0.85, 0.95, 1.15, 0.65]
    prods = [("Enterprise Router X200", "Networking", 85000), ("WiFi 6 Access Point", "Networking", 18500),
             ("Fiber Modem F1", "Networking", 4200), ("Business Laptop Pro 14", "Devices", 98000),
             ("Smartphone S12", "Devices", 32000), ("4G Pocket Router", "Devices", 3900),
             ("Cloud Backup 1TB", "Cloud Services", 24000), ("Business Email Suite", "Cloud Services", 9600),
             ("Corporate Data SIM Pack", "Connectivity", 5500), ("Annual Support Contract", "Services", 36000)]
    custs = ["Apex Traders", "Bengal Textiles", "Delta Pharma", "Meghna Foods", "Padma Logistics", "Jamuna Builders",
             "Royal Agro", "Star Garments", "Unity Steel", "Summit Tech", "Golden Electronics", "Rupali Hospital",
             "Eastern Bank Branch", "Horizon School", "Nova Foods", "Crescent Pharma"]
    y, m = today.year, today.month - 11
    while m < 1:
        m += 12
        y -= 1
    d, rows, o, k = dt.date(y, m, 1), [], 50000, 0
    while d <= today:
        wd = (d.weekday() + 1) % 7  # JS getDay: Sunday=0
        f = 0.25 if wd == 5 else 0.6 if wd == 6 else 1
        grow = 1 + 0.02 * k / 30
        i = 0
        for t, sps in teams.items():
            for sp in sps:
                n = int(r() * 2.2 * skill[i] * f * grow)
                i += 1
                for _ in range(n):
                    p = prods[int(r() ** 1.6 * len(prods))]
                    q = [1, 1, 1, 2, 2, 3, 5, 10][int(r() * 8)]
                    o += 1
                    c = custs[int(r() * len(custs))]
                    rows.append((pd.Timestamp(d), f"SO-{o}", sp, t, c, p[0], p[1], q,
                                 round(p[2] * q * (0.95 if r() < 0.2 else 1), 2)))
        d += dt.timedelta(days=1)
        k += 1
    return pd.DataFrame(rows, columns=["date", "order", "salesperson", "team", "customer", "product", "category", "qty", "amount"])


# ---------------------------------------------------------------- analytics
FILTER_FIELDS = ["salesperson", "team", "customer", "product", "category"]


def filt(df: pd.DataFrame, start=None, end=None, filters=None):
    rows = df
    if start:
        rows = rows[rows["date"] >= pd.Timestamp(start)]
    if end:
        rows = rows[rows["date"] <= pd.Timestamp(end)]
    used = {}
    for k, v in (filters or {}).items():
        if k in FILTER_FIELDS and v:
            rows = rows[rows[k].str.lower().str.contains(str(v).lower(), regex=False)]
            used[k] = sorted(rows[k].unique().tolist())[:10]
    return rows, used


def totals(rows: pd.DataFrame) -> dict:
    rev, orders = float(rows["amount"].sum()), int(rows["order"].nunique())
    return {"revenue": round(rev, 2), "orders": orders, "units": float(rows["qty"].sum()),
            "customers": int(rows["customer"].nunique()), "avg_order_value": round(rev / orders, 2) if orders else 0}


TIME_GROUPS = {"day": "D", "week": "W-MON", "month": "M", "year": "Y"}


def breakdown(df, group_by="salesperson", metric="revenue", start=None, end=None, top=10, filters=None) -> dict:
    rows, used = filt(df, start, end, filters)
    metric = metric if metric in ("revenue", "orders", "units") else "revenue"
    rows = rows.copy()
    if group_by in TIME_GROUPS:
        if group_by == "day":
            rows["key"] = rows["date"].dt.strftime("%Y-%m-%d")
        elif group_by == "week":
            rows["key"] = (rows["date"] - pd.to_timedelta(rows["date"].dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
        elif group_by == "month":
            rows["key"] = rows["date"].dt.strftime("%Y-%m")
        else:
            rows["key"] = rows["date"].dt.strftime("%Y")
    else:
        group_by = group_by if group_by in FILTER_FIELDS else "salesperson"
        rows["key"] = rows[group_by]
    g = rows.groupby("key").agg(revenue=("amount", "sum"), orders=("order", "nunique"), units=("qty", "sum")).reset_index()
    g = g.rename(columns={"key": "name"})
    g["revenue"] = g["revenue"].round(2)
    tot = totals(rows)
    g["share_pct"] = (g["revenue"] / tot["revenue"] * 100).round(2) if tot["revenue"] else 0
    time = group_by in TIME_GROUPS
    if time:
        g = g.sort_values("name")
        g["growth_pct"] = (g[metric].pct_change() * 100).round(2)
    else:
        g = g.sort_values(metric, ascending=False)
    n = len(g)
    if not time:
        g = g.head(min(int(top or 10), 50))
    return {"group_by": group_by, "metric": metric, "period": [start, end], "filters_matched": used,
            "total": tot, "groups_total": n, "rows": json.loads(g.to_json(orient="records")),
            "chart": "line" if time else "bar"}


def overview(df) -> dict:
    return {"first_date": df["date"].min().strftime("%Y-%m-%d"), "last_date": df["date"].max().strftime("%Y-%m-%d"),
            "lines": len(df), "teams": sorted(df["team"].unique().tolist()),
            "salespeople": sorted(df["salesperson"].unique().tolist()),
            "categories": sorted(df["category"].unique().tolist()),
            "products": sorted(df["product"].unique().tolist())[:80],
            "customers_count": int(df["customer"].nunique()),
            "customers_sample": sorted(df["customer"].unique().tolist())[:40]}


def compare(df, a_start, a_end, b_start, b_end, filters=None) -> dict:
    A, used = filt(df, a_start, a_end, filters)
    B, _ = filt(df, b_start, b_end, filters)
    ta, tb = totals(A), totals(B)
    ch = {k: {"change": round(ta[k] - tb[k], 2),
              "change_pct": round((ta[k] - tb[k]) / tb[k] * 100, 2) if tb[k] else None} for k in ta}
    return {"period_a": [a_start, a_end], "period_b": [b_start, b_end], "a": ta, "b": tb, "change": ch,
            "filters_matched": used, "compare": True}


# ---------------------------------------------------------------- formatting & charts
def money(v, cur, dec=2):
    return f"{cur} {v:,.{dec}f}"


def short(v):
    a = abs(v)
    return f"{v / 1e7:.2f} Cr" if a >= 1e7 else f"{v / 1e5:.2f} L" if a >= 1e5 else f"{v:,.0f}"


COBALT = "#1240e0"


def bar_chart(data: pd.DataFrame, value="revenue", label="Sales"):
    if data.empty:
        st.caption("No sales in this period.")
        return
    data = data.copy()
    data["label"] = data[value].map(short) if value == "revenue" else data[value].map(lambda x: f"{x:,.0f}")
    base = alt.Chart(data).encode(
        y=alt.Y("name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=180)),
        x=alt.X(f"{value}:Q", title=label, axis=alt.Axis(format="~s")),
        tooltip=[alt.Tooltip("name:N", title="Name"), alt.Tooltip(f"{value}:Q", title=label, format=",.2f")],
    )
    chart = base.mark_bar(color=COBALT, cornerRadiusEnd=3) + base.mark_text(align="left", dx=4).encode(text="label:N")
    st.altair_chart(chart.properties(height=max(120, 30 * len(data))), width="stretch")


def line_chart(data: pd.DataFrame, value="revenue", label="Sales"):
    if data.empty:
        st.caption("No data.")
        return
    chart = alt.Chart(data).mark_line(color=COBALT, point=alt.OverlayMarkDef(color=COBALT, size=50)).encode(
        x=alt.X("name:N", title=None, sort=None),
        y=alt.Y(f"{value}:Q", title=label, axis=alt.Axis(format="~s")),
        tooltip=[alt.Tooltip("name:N", title="Period"), alt.Tooltip(f"{value}:Q", title=label, format=",.2f")],
    )
    st.altair_chart(chart.properties(height=280), width="stretch")


def answer_chart(res: dict | None):
    if not res:
        return
    if res.get("compare"):
        data = pd.DataFrame([{"name": f"{res['period_a'][0]} to {res['period_a'][1]}", "revenue": res["a"]["revenue"]},
                             {"name": f"{res['period_b'][0]} to {res['period_b'][1]}", "revenue": res["b"]["revenue"]}])
        bar_chart(data)
    elif res.get("rows"):
        data = pd.DataFrame(res["rows"])
        if res["chart"] == "line" and len(data) > 1:
            line_chart(data, res["metric"], res["metric"].title())
        else:
            bar_chart(data, res["metric"], res["metric"].title())


# ---------------------------------------------------------------- Claude
FILTER_SCHEMA = {"type": "object", "properties": {k: {"type": "string"} for k in FILTER_FIELDS}}
TOOLS = [
    {"name": "get_data_overview",
     "description": "Date range covered, row count and the exact names of teams, salespeople, products, categories and customers. Use when unsure of names or dates.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_sales_summary",
     "description": "Totals for a date range: revenue (net amount), orders, units, customers, average order value. Filters match names partially, case-insensitive.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "string", "description": "YYYY-MM-DD inclusive"},
                                                         "end": {"type": "string", "description": "YYYY-MM-DD inclusive"},
                                                         "filters": FILTER_SCHEMA}, "required": ["start", "end"]}},
    {"name": "get_sales_breakdown",
     "description": "Group sales in a date range by salesperson, team, customer, product, category, day, week, month or year. Rankings are sorted by the metric; time groups are in date order with growth_pct versus the previous group. The answer's chart is drawn from the last breakdown or comparison you call.",
     "input_schema": {"type": "object", "properties": {
         "group_by": {"type": "string", "enum": FILTER_FIELDS + list(TIME_GROUPS)},
         "metric": {"type": "string", "enum": ["revenue", "orders", "units"]},
         "start": {"type": "string"}, "end": {"type": "string"}, "top": {"type": "integer"},
         "filters": FILTER_SCHEMA}, "required": ["group_by", "start", "end"]}},
    {"name": "compare_periods",
     "description": "Compare totals of two date ranges (A versus B) with change and change %. For an unfinished period compare like-for-like days.",
     "input_schema": {"type": "object", "properties": {"a_start": {"type": "string"}, "a_end": {"type": "string"},
                                                         "b_start": {"type": "string"}, "b_end": {"type": "string"},
                                                         "filters": FILTER_SCHEMA},
                      "required": ["a_start", "a_end", "b_start", "b_end"]}},
]


def run_tool(df, name, args):
    if name == "get_data_overview":
        return overview(df), None
    if name == "get_sales_summary":
        rows, used = filt(df, args.get("start"), args.get("end"), args.get("filters"))
        return {"period": [args.get("start"), args.get("end")], "filters_matched": used, **totals(rows)}, None
    if name == "get_sales_breakdown":
        r = breakdown(df, **{k: args[k] for k in ("group_by", "metric", "start", "end", "top", "filters") if k in args})
        return r, r
    if name == "compare_periods":
        r = compare(df, args["a_start"], args["a_end"], args["b_start"], args["b_end"], args.get("filters"))
        return r, r
    return {"error": f"Unknown tool {name}"}, None


def system_prompt(cur):
    return f"""You are a sales analytics assistant. Answer questions about the user's sales data using ONLY the tools. Today is {TODAY.isoformat()}. Currency: {cur}.
Rules: every number you state must come from a tool result; never estimate or invent figures or names. If a tool returns nothing, say no data exists for that period and give the date range the data covers (use get_data_overview). Convert relative dates (this month, last month, this year, last 7 days) into exact YYYY-MM-DD ranges yourself. For an unfinished month compared with a past month, compare the same number of days and say so. "Sales" means revenue unless the user says orders or units. If a name is ambiguous (filters_matched lists several), ask which one.
Format: Markdown with **bold** and "- " bullets only, no tables or headings. Lead with the direct answer, then 2-4 bullets, then one line starting "How this was calculated:". Money as {cur} 1,234,567.00. The page draws a chart from your last breakdown or comparison automatically, so call get_sales_breakdown for rankings and trends."""


def get_secret(name, default=None):
    try:
        return st.secrets.get(name, os.getenv(name, default))
    except Exception:
        return os.getenv(name, default)


def ask_claude(df, history, question, cur):
    import anthropic

    client = anthropic.Anthropic(api_key=get_secret("ANTHROPIC_API_KEY"))
    model = get_secret("CLAUDE_MODEL", "claude-sonnet-5-5")
    messages = [{"role": m["role"], "content": m["content"]} for m in history[-8:]]
    messages.append({"role": "user", "content": question})
    last = None
    for _ in range(8):
        resp = client.messages.create(model=model, max_tokens=4000, system=system_prompt(cur), tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            return text or "I could not produce an answer. Please rephrase the question.", last
        results = []
        for b in resp.content:
            if b.type == "tool_use":
                try:
                    out, chart = run_tool(df, b.name, b.input or {})
                    last = chart or last
                except Exception as e:  # report tool errors back to Claude
                    out = {"error": str(e)}
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, default=str)})
        messages.append({"role": "user", "content": results})
    return "The question needed too many steps. Please ask something narrower.", last


# ---------------------------------------------------------------- state & sidebar
if "df" not in st.session_state:
    st.session_state.df, st.session_state.source, st.session_state.problems, st.session_state.mapping = sample(TODAY), "Sample data (fictional)", [], {}
    st.session_state.chat = []

with st.sidebar:
    st.header("Your data")
    up = st.file_uploader("Excel (.xlsx, .xls) or CSV", type=["csv", "xlsx", "xls"])
    if up is not None and st.session_state.get("file_id") != up.file_id:
        try:
            raw = pd.read_csv(up, sep=None, engine="python", encoding="utf-8-sig") if up.name.lower().endswith(".csv") else pd.read_excel(up)
            rows, problems, mapping = import_frame(raw)
            if rows is None:
                st.error(" ".join(problems))
            else:
                st.session_state.update(df=rows, source=up.name, problems=problems, mapping=mapping, chat=[], file_id=up.file_id)
        except Exception as e:
            st.error(f"Could not read the file: {e}")
    if st.button("Use sample data", width="stretch"):
        st.session_state.update(df=sample(TODAY), source="Sample data (fictional)", problems=[], mapping={}, chat=[], file_id=None)
    cur = st.selectbox("Currency", ["BDT", "USD", "EUR", "INR", "GBP"])
    st.caption("Files stay in this session only. They are not saved on the server.")

df: pd.DataFrame = st.session_state.df
first, last_d = df["date"].min().date(), df["date"].max().date()
st.title("Sales AI Assistant")
st.caption(f"{st.session_state.source} · {len(df):,} sales lines · {first} to {last_d}")

tab_ask, tab_dash, tab_data = st.tabs(["💬 Ask", "📊 Dashboard", "📁 Data file"])

# ---------------------------------------------------------------- Ask
with tab_ask:
    has_key = bool(get_secret("ANTHROPIC_API_KEY"))
    if not has_key:
        st.info("AI answers are off because no `ANTHROPIC_API_KEY` is set. Add it under **App settings → Secrets** on Streamlit Cloud. The Dashboard tab works without it.")
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("chart"):
                answer_chart(m["chart"])
    chips = ["Who is the top salesperson this month?", "Compare this month with last month", "Show monthly sales growth",
             "Which products sell the most this year?", "Sales by team this month", "Top 5 customers this year"]
    picked = None
    cols = st.columns(3)
    for i, c in enumerate(chips):
        if cols[i % 3].button(c, key=f"chip{i}", width="stretch", disabled=not has_key):
            picked = c
    q = st.chat_input("Ask about your sales, e.g. Who is the top salesperson this month?", disabled=not has_key) or picked
    if q:
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            with st.spinner("Checking the data..."):
                try:
                    text, chart = ask_claude(df, st.session_state.chat, q, cur)
                except Exception as e:
                    text, chart = f"Something went wrong while answering: {e}", None
            st.markdown(text)
            answer_chart(chart)
        st.session_state.chat += [{"role": "user", "content": q}, {"role": "assistant", "content": text, "chart": chart}]
    st.caption("Answers come only from the loaded data, through calculations in this app. Claude never guesses numbers.")

# ---------------------------------------------------------------- Dashboard
with tab_dash:
    ms = TODAY.replace(day=1)
    le = ms - dt.timedelta(days=1)
    ls = le.replace(day=1)
    same = ls.replace(day=min(TODAY.day, le.day))
    cur_t, prev_t = totals(filt(df, ms, TODAY)[0]), totals(filt(df, ls, same)[0])
    ytd = totals(filt(df, TODAY.replace(month=1, day=1), TODAY)[0])

    def delta(a, b):
        return f"{(a - b) / b * 100:.1f}% vs same days last month" if b else None

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Sales this month", money(cur_t["revenue"], cur, 0), delta(cur_t["revenue"], prev_t["revenue"]))
    k2.metric("Orders this month", f"{cur_t['orders']:,}", delta(cur_t["orders"], prev_t["orders"]))
    k3.metric("Average order", money(cur_t["avg_order_value"], cur), f"{cur_t['customers']} customers", delta_color="off")
    k4.metric("Sales this year", money(ytd["revenue"], cur, 0), f"{ytd['orders']:,} orders since 1 January", delta_color="off")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Monthly sales")
        mon = pd.DataFrame(breakdown(df, "month")["rows"]).tail(12)
        line_chart(mon)
        if not mon.empty and mon.iloc[-1]["name"] == TODAY.strftime("%Y-%m"):
            st.caption("The last point is the current month so far, not a full month.")
    with c2:
        st.subheader("Top salespeople, this month")
        bar_chart(pd.DataFrame(breakdown(df, "salesperson", start=ms, end=TODAY, top=8)["rows"]))
    c3, c4 = st.columns(2)
    with c3:
        st.subheader("Sales by team, this month")
        bar_chart(pd.DataFrame(breakdown(df, "team", start=ms, end=TODAY)["rows"]))
    with c4:
        st.subheader("Top products, this month")
        bar_chart(pd.DataFrame(breakdown(df, "product", start=ms, end=TODAY, top=8)["rows"]))

# ---------------------------------------------------------------- Data
with tab_data:
    d1, d2 = st.columns(2)
    with d1:
        st.subheader("Loaded file")
        if st.session_state.mapping:
            st.success(f"{len(df):,} rows loaded from {st.session_state.source}.")
            st.caption("Columns used: " + ", ".join(f"{dict((k, l) for k, l, *_ in COLS)[k]} ← {v}" for k, v in st.session_state.mapping.items()))
        else:
            st.write("Using the fictional sample data. Add your own file in the sidebar.")
        if st.session_state.problems:
            st.warning(f"Some rows were skipped because of problems:\n\n" + "\n".join(f"- {p}" for p in st.session_state.problems))
    with d2:
        st.subheader("What the file needs")
        st.write("One row per sold product line. The first row holds column names; the names below and common variants are recognised.")
        st.dataframe(pd.DataFrame([{"Column": l, "Needed": "Yes" if r else "Optional", "Also accepted": ", ".join(a)} for _, l, r, a in COLS]),
                     hide_index=True, width="stretch")
        st.write("Dates can be 2026-12-04, 04/12/2026 (day first) or Excel dates. Amount can be left out if Quantity and Unit Price are given.")
        st.download_button("Download template (CSV)", TEMPLATE, "sales_template.csv", "text/csv")
    st.subheader("Loaded rows (first 15)")
    st.dataframe(df.head(15).assign(date=lambda x: x["date"].dt.strftime("%Y-%m-%d")), hide_index=True, width="stretch")
