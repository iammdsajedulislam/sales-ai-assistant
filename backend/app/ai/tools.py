"""Tools the AI assistant can call, and the server-side chart/table builder.

Claude never writes SQL and never sees data outside the user's scope: each tool
calls the analytics engine with the logged-in user's ``DataScope``. Charts and
tables are built here from the actual tool results (Claude only chooses which
result to show and how), so a chart can never contain an invented number.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..services.analytics import (
    DIMENSIONS, METRICS, PERIOD_PRESETS, TIME_GRAINS, Analytics, AnalyticsError, Filters,
)

# --------------------------------------------------------------------------- schemas

_PERIOD_PROPS = {
    "period": {
        "type": "string",
        "description": "Preset period: " + ", ".join(PERIOD_PRESETS)
        + ". Also 'YYYY-MM' for a calendar month or 'YYYY' for a year. Ignored if start_date/end_date are given.",
    },
    "start_date": {"type": "string", "description": "Explicit start date YYYY-MM-DD (inclusive)."},
    "end_date": {"type": "string", "description": "Explicit end date YYYY-MM-DD (inclusive)."},
}
_FILTER_PROPS = {
    "team": {"type": "array", "items": {"type": "string"}, "description": "Team name(s) to filter by."},
    "salesperson": {"type": "array", "items": {"type": "string"}, "description": "Salesperson name(s)."},
    "product": {"type": "array", "items": {"type": "string"}, "description": "Product name(s) or SKU(s)."},
    "customer": {"type": "array", "items": {"type": "string"}, "description": "Customer name(s)."},
    "category": {"type": "array", "items": {"type": "string"}, "description": "Product category name(s)."},
}
_PERIOD_OBJ = {"type": "object", "properties": _PERIOD_PROPS, "additionalProperties": False}

TOOLS: list[dict] = [
    {
        "name": "get_data_overview",
        "description": (
            "Returns today's date, the date range covered by the sales data, the teams, salespeople, products, "
            "categories the user can access, and the user's access scope. Call this to check exact names, "
            "or to find out whether data exists for a period, before answering."
        ),
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_sales_summary",
        "description": (
            "Total revenue, number of orders, units, distinct customers and average order value for a period, "
            "optionally filtered by team, salesperson, product, customer or category."
        ),
        "input_schema": {"type": "object", "properties": {**_PERIOD_PROPS, **_FILTER_PROPS},
                         "additionalProperties": False},
    },
    {
        "name": "get_sales_breakdown",
        "description": (
            "Sales grouped by a dimension (salesperson, team, product, category, customer, city, segment) and "
            "ranked by a metric, or grouped by time (day, week, month, quarter, year) as a trend with "
            "period-over-period growth_pct. Use for top/bottom performers, best-selling products, "
            "top customers, per-salesperson totals, and daily/weekly/monthly reports."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "group_by": {"type": "string", "enum": DIMENSIONS + TIME_GRAINS},
                "metric": {"type": "string", "enum": METRICS,
                           "description": "Ranking metric for dimension groupings. Default revenue."},
                "sort": {"type": "string", "enum": ["desc", "asc"], "description": "desc = highest first."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100,
                          "description": "Max groups to return (dimension groupings). Default 10."},
                **_PERIOD_PROPS, **_FILTER_PROPS,
            },
            "required": ["group_by"],
            "additionalProperties": False,
        },
    },
    {
        "name": "compare_periods",
        "description": (
            "Compare two periods (e.g. this month vs last month): revenue, orders, units, customers and AOV with "
            "absolute and % change. If period_a is the current, unfinished month and period_b is last month, a "
            "like-for-like comparison over the same days is included. Optional group_by compares per group."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "period_a": {**_PERIOD_OBJ, "description": "The current/primary period."},
                "period_b": {**_PERIOD_OBJ, "description": "The period to compare against."},
                "group_by": {"type": "string", "enum": DIMENSIONS},
                **_FILTER_PROPS,
            },
            "required": ["period_a", "period_b"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_target_achievement",
        "description": (
            "Sales targets vs actual sales with achievement %, gap and status (target met / below target / "
            "on pace / behind pace). Level: salesperson, team or company. Set only_below_target to list who "
            "is below target (or behind pace in an unfinished period)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "level": {"type": "string", "enum": ["salesperson", "team", "company"]},
                "only_below_target": {"type": "boolean"},
                **_PERIOD_PROPS, **_FILTER_PROPS,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_sales_forecast",
        "description": (
            "Sales forecast: run-rate projection for the current month and a linear-trend forecast for the "
            "coming months, with the method and its fit. Forecasts are estimates and must be labelled as such."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "months_ahead": {"type": "integer", "minimum": 1, "maximum": 12},
                **_FILTER_PROPS,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "show_visual",
        "description": (
            "Display a result from an earlier tool call in this turn to the user as a table, chart or KPI cards. "
            "The server builds the visual from the stored result, so pass the result_id, not the numbers. "
            "Use 'kpi' for summaries, 'bar' for rankings/comparisons, 'line' for trends and forecasts, "
            "'pie' for shares (few groups), 'table' for detailed lists."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "result_id": {"type": "string"},
                "type": {"type": "string", "enum": ["table", "bar", "line", "pie", "kpi"]},
                "title": {"type": "string"},
                "metrics": {"type": "array", "items": {"type": "string"},
                            "description": "Optional column keys to plot/show, e.g. ['revenue'] or ['target','actual']."},
            },
            "required": ["result_id", "type", "title"],
            "additionalProperties": False,
        },
    },
]

# --------------------------------------------------------------------------- formats

CURRENCY_KEYS = {"revenue", "avg_order_value", "target", "actual", "gap", "change", "current_revenue",
                 "previous_revenue", "forecast_revenue", "low", "high", "current", "previous",
                 "sales_to_date", "run_rate_projection"}


def fmt_kind(key: str) -> str:
    if key.endswith("_pct"):
        return "percent"
    if key in CURRENCY_KEYS:
        return "currency"
    return "number"


LABELS = {
    "name": "Name", "revenue": "Revenue", "orders": "Orders", "units": "Units", "customers": "Customers",
    "avg_order_value": "Avg order value", "share_of_revenue_pct": "Share %", "rank": "#",
    "period": "Period", "growth_pct": "Growth %", "target": "Target", "actual": "Actual",
    "gap": "Gap to target", "achievement_pct": "Achievement %", "pace_pct": "Pace %", "status": "Status",
    "team": "Team", "current_revenue": "Current", "previous_revenue": "Previous", "change": "Change",
    "change_pct": "Change %", "forecast_revenue": "Forecast", "low": "Low", "high": "High",
}


def label(key: str) -> str:
    return LABELS.get(key, key.replace("_", " ").capitalize())


# --------------------------------------------------------------------------- registry


@dataclass
class ToolContext:
    analytics: Analytics
    prefix: str = "r"
    results: dict[str, dict] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    visuals: list[dict] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)

    def store(self, kind: str, result: dict) -> str:
        rid = f"{self.prefix}{len(self.results) + 1}"
        self.results[rid] = result
        self.kinds[rid] = kind
        return rid

    def used_meta(self) -> dict:
        """Period / filters / notes of every data result, shown under the answer."""
        periods, filters, notes = [], [], []
        scope = self.analytics.scope.description
        for rid, res in self.results.items():
            m = res.get("meta") or {}
            if m.get("period") and self.kinds[rid] != "forecast":
                p = m["period"]["label"]
                if p not in periods:
                    periods.append(p)
            if m.get("compared_with"):
                p = m["compared_with"]["label"]
                if p not in periods:
                    periods.append(p)
            for f in m.get("filters", []):
                if f not in filters:
                    filters.append(f)
            for n in m.get("notes", []):
                if n not in notes:
                    notes.append(n)
        if len(filters) > 1 and "None (all data you can access)" in filters:
            filters.remove("None (all data you can access)")
        return {"periods": periods, "filters": filters, "access_scope": scope, "notes": notes,
                "currency": self.analytics.currency}


def _filters(a: Analytics, args: dict) -> Filters:
    return a.resolve_filters(
        team=args.get("team"), salesperson=args.get("salesperson"), product=args.get("product"),
        customer=args.get("customer"), category=args.get("category"),
    )


def _period(a: Analytics, args: dict | None):
    args = args or {}
    return a.period(args.get("period"), args.get("start_date"), args.get("end_date"))


def execute_tool(ctx: ToolContext, name: str, args: dict) -> tuple[dict, bool]:
    """Run a tool. Returns (result, is_error)."""
    a = ctx.analytics
    ctx.calls.append({"tool": name, "input": args})
    try:
        if name == "get_data_overview":
            res = a.data_overview()
            return {"result_id": ctx.store("overview", res), **res}, False
        if name == "get_sales_summary":
            res = a.summary(_period(a, args), _filters(a, args))
            return {"result_id": ctx.store("summary", res), **res}, False
        if name == "get_sales_breakdown":
            group_by = args.get("group_by")
            if group_by not in DIMENSIONS + TIME_GRAINS:
                raise AnalyticsError(f"group_by must be one of {DIMENSIONS + TIME_GRAINS}")
            res = a.breakdown(
                _period(a, args), _filters(a, args), group_by,
                metric=args.get("metric") or "revenue", sort=args.get("sort") or "desc",
                limit=int(args.get("limit") or 10),
            )
            kind = "trend" if group_by in TIME_GRAINS else "breakdown"
            return {"result_id": ctx.store(kind, res), **res}, False
        if name == "compare_periods":
            res = a.compare(_period(a, args.get("period_a")), _period(a, args.get("period_b")),
                            _filters(a, args), args.get("group_by"))
            return {"result_id": ctx.store("compare", res), **res}, False
        if name == "get_target_achievement":
            res = a.targets(_period(a, args), _filters(a, args), level=args.get("level") or "salesperson",
                            only_below_target=bool(args.get("only_below_target")))
            return {"result_id": ctx.store("targets", res), **res}, False
        if name == "get_sales_forecast":
            res = a.forecast(_filters(a, args), months_ahead=int(args.get("months_ahead") or 3))
            return {"result_id": ctx.store("forecast", res), **res}, False
        if name == "show_visual":
            vis = build_visual(ctx, args.get("result_id", ""), args.get("type", "table"),
                               args.get("title") or "", args.get("metrics"))
            ctx.visuals.append(vis)
            return {"ok": True, "shown": vis["type"], "title": vis["title"]}, False
        return {"error": f"Unknown tool {name}"}, True
    except AnalyticsError as exc:
        return {"error": str(exc), "error_type": type(exc).__name__}, True
    except (TypeError, ValueError) as exc:
        return {"error": f"Invalid input: {exc}"}, True


def tool_result_text(result: dict) -> str:
    return json.dumps(result, default=str, separators=(",", ":"))


# --------------------------------------------------------------------------- visuals


def _columns(rows: list[dict], keys: list[str] | None = None) -> list[dict]:
    if not rows:
        return []
    keys = keys or [k for k in rows[0].keys() if k not in ("start", "end", "partial")]
    return [{"key": k, "label": label(k), "format": fmt_kind(k)} for k in keys]


def build_visual(ctx: ToolContext, result_id: str, vtype: str, title: str,
                 metrics: list[str] | None = None) -> dict:
    if result_id not in ctx.results:
        raise AnalyticsError(f"Unknown result_id '{result_id}'. Use a result_id returned in this turn.")
    res, kind = ctx.results[result_id], ctx.kinds[result_id]
    meta = res.get("meta", {})
    period = (meta.get("period") or {}).get("label")
    base = {"title": title, "period": period, "currency": ctx.analytics.currency}

    if kind == "summary":
        m = res["metrics"]
        keys = metrics or ["revenue", "orders", "customers", "avg_order_value"]
        items = [{"label": label(k), "value": m[k], "format": fmt_kind(k)} for k in keys if k in m]
        if vtype != "kpi":
            return {**base, "type": "table", "columns": _columns([{"metric": "", "value": 0}]),
                    "rows": [{"metric": i["label"], "value": i["value"]} for i in items]}
        return {**base, "type": "kpi", "items": items}

    if kind == "compare":
        comp = res["comparison"]
        b_label = res["period_b"]["label"]
        if res.get("like_for_like") and not res.get("rows"):
            # Unfinished month: compare with the same days of last month so the change is fair.
            comp = res["like_for_like"]["comparison"]
            b_label = res["like_for_like"]["period"]["label"]
        if res.get("rows") and vtype in ("bar", "table", "line"):
            rows = res["rows"]
            if vtype == "table":
                return {**base, "type": "table", "columns": _columns(rows), "rows": rows}
            return {**base, "type": "bar", "x_key": "name", "data": rows,
                    "series": [{"key": "current_revenue", "label": res["period_a"]["label"]},
                               {"key": "previous_revenue", "label": res["period_b"]["label"]}],
                    "format": "currency"}
        if vtype == "bar":
            keys = metrics or ["revenue"]
            data = [{"name": b_label, **{k: comp[k]["previous"] for k in keys}},
                    {"name": res["period_a"]["label"], **{k: comp[k]["current"] for k in keys}}]
            return {**base, "type": "bar", "x_key": "name", "data": data,
                    "series": [{"key": k, "label": label(k)} for k in keys], "format": fmt_kind(keys[0])}
        keys = metrics or ["revenue", "orders", "customers", "avg_order_value"]
        items = [{"label": label(k), "value": comp[k]["current"], "format": fmt_kind(k),
                  "previous": comp[k]["previous"], "delta_pct": comp[k]["change_pct"]} for k in keys if k in comp]
        if vtype == "table":
            rows = [{"metric": label(k), "current": comp[k]["current"], "previous": comp[k]["previous"],
                     "change": comp[k]["change"], "change_pct": comp[k]["change_pct"]} for k in keys if k in comp]
            return {**base, "type": "table", "columns": _columns(rows), "rows": rows}
        return {**base, "type": "kpi", "items": items,
                "subtitle": f"vs {b_label}"}

    if kind == "forecast":
        data = [{"period": h["period"], "actual": h["revenue"]} for h in res.get("history", [])]
        cm = res["current_month"]
        data.append({"period": cm["month"][:3] + " " + cm["month"][-4:], "actual": cm["sales_to_date"],
                     "forecast_revenue": None})
        for f in res.get("forecast", []):
            hit = next((d for d in data if d["period"] == f["period"]), None)
            if hit:
                hit.update(forecast_revenue=f["forecast_revenue"], low=f["low"], high=f["high"])
            else:
                data.append({"period": f["period"], "forecast_revenue": f["forecast_revenue"],
                             "low": f["low"], "high": f["high"]})
        if vtype == "table":
            rows = res.get("forecast", [])
            return {**base, "type": "table", "columns": _columns(rows), "rows": rows}
        return {**base, "type": "line", "x_key": "period", "data": data, "format": "currency",
                "series": [{"key": "actual", "label": "Actual"},
                           {"key": "forecast_revenue", "label": "Forecast", "dashed": True}]}

    if kind == "overview":
        rows = res.get("salespeople", [])
        return {**base, "type": "table", "columns": _columns(rows), "rows": rows}

    rows = res.get("rows", [])
    if kind == "targets":
        default_series = ["target", "actual"]
        x_key = "name"
    elif kind == "trend":
        default_series = ["revenue"]
        x_key = "period"
    else:
        default_series = [res.get("metric") or "revenue"]
        x_key = "name"
    series = [m for m in (metrics or default_series) if rows and m in rows[0]] or default_series
    if vtype == "table":
        keys = None
        if kind == "breakdown":
            keys = ["rank", "name", "revenue", "orders", "units", "customers", "avg_order_value",
                    "share_of_revenue_pct"]
        elif kind == "trend":
            keys = ["period", "revenue", "orders", "units", "customers", "avg_order_value", "growth_pct"]
        return {**base, "type": "table", "columns": _columns(rows, keys), "rows": rows}
    if vtype == "kpi" and kind == "targets" and len(rows) == 1:
        r = rows[0]
        keys = [k for k in ("actual", "target", "achievement_pct", "pace_pct") if r.get(k) is not None]
        return {**base, "type": "kpi", "subtitle": f"{r['name']} · {r['status']}",
                "items": [{"label": label(k), "value": r[k], "format": fmt_kind(k)} for k in keys]}
    if vtype == "kpi":
        items = [{"label": r.get(x_key), "value": r.get(series[0]), "format": fmt_kind(series[0])} for r in rows[:8]]
        return {**base, "type": "kpi", "items": items}
    if vtype == "pie":
        return {**base, "type": "pie", "name_key": x_key, "value_key": series[0], "data": rows,
                "format": fmt_kind(series[0])}
    return {**base, "type": vtype if vtype in ("bar", "line") else "bar", "x_key": x_key, "data": rows,
            "series": [{"key": s, "label": label(s)} for s in series], "format": fmt_kind(series[0])}


def default_visuals(ctx: ToolContext) -> list[dict]:
    """If the model showed nothing, show the most relevant result automatically."""
    out = []
    for rid in reversed(list(ctx.results)):
        kind = ctx.kinds[rid]
        res = ctx.results[rid]
        try:
            if kind == "summary":
                out.append(build_visual(ctx, rid, "kpi", "Summary"))
            elif kind == "breakdown" and res.get("rows"):
                out.append(build_visual(ctx, rid, "bar", f"Sales by {res['group_by']}"))
                out.append(build_visual(ctx, rid, "table", "Details"))
            elif kind == "trend" and res.get("rows"):
                out.append(build_visual(ctx, rid, "line", f"Sales by {res['group_by']}"))
            elif kind == "compare":
                out.append(build_visual(ctx, rid, "kpi", "Comparison"))
            elif kind == "targets" and res.get("rows"):
                out.append(build_visual(ctx, rid, "bar", "Target vs achievement"))
                out.append(build_visual(ctx, rid, "table", "Details"))
            elif kind == "forecast":
                out.append(build_visual(ctx, rid, "line", "Sales forecast"))
        except AnalyticsError:
            continue
        if out:
            break
    return out
