"""Rule-based question understanding, used when no Claude API key is configured.

It recognises the common sales questions (totals, rankings, trends, growth,
comparisons, targets, forecasts) and answers them with the same analytics
engine and visuals as the Claude path. It is deliberately conservative: if it
cannot understand a question it asks the user to rephrase rather than guess.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select

from ..models import Customer, Product, Salesperson, Team
from ..services.analytics import AnalyticsError, add_months
from .tools import ToolContext, build_visual, execute_tool

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})


def money(v: float | None, cur: str) -> str:
    return f"{cur} {v:,.2f}" if v is not None else "n/a"


def pct(v: float | None) -> str:
    return f"{v:+.2f}%" if v is not None else "n/a (no previous value)"


def pct_plain(v: float | None) -> str:
    return f"{v:.2f}%" if v is not None else "n/a"


GRAIN_TITLE = {"day": "Daily", "week": "Weekly", "month": "Monthly", "quarter": "Quarterly", "year": "Yearly"}


@dataclass
class Parsed:
    intent: str | None = None
    period: dict | None = None
    period_b: dict | None = None
    group_by: str | None = None
    metric: str = "revenue"
    sort: str = "desc"
    limit: int = 10
    granularity: str | None = None
    below: bool = False
    level: str | None = None
    filters: dict = field(default_factory=dict)
    defaulted_period: bool = False


def _period_from(text: str, today: date) -> list[dict]:
    """Find period expressions in the order they appear."""
    t = text.lower()
    found: list[tuple[int, dict]] = []
    patterns = [
        (r"\btoday'?s?\b", {"period": "today"}),
        (r"\byesterday\b", {"period": "yesterday"}),
        (r"\bthis week\b|\bcurrent week\b|\bweek to date\b", {"period": "this_week"}),
        (r"\blast week\b|\bprevious week\b", {"period": "last_week"}),
        (r"\bthis month\b|\bcurrent month\b|\bmonth to date\b|\bmtd\b", {"period": "this_month"}),
        (r"\blast month\b|\bprevious month\b", {"period": "last_month"}),
        (r"\bthis quarter\b|\bcurrent quarter\b", {"period": "this_quarter"}),
        (r"\blast quarter\b|\bprevious quarter\b", {"period": "last_quarter"}),
        (r"\bthis year\b|\bcurrent year\b|\byear to date\b|\bytd\b", {"period": "this_year"}),
        (r"\blast year\b|\bprevious year\b", {"period": "last_year"}),
        (r"\blast 12 months\b|\bpast 12 months\b|\bpast year\b", {"period": "last_12_months"}),
        (r"\ball time\b|\bever\b|\boverall\b", {"period": "all_time"}),
    ]
    for pat, val in patterns:
        for m in re.finditer(pat, t):
            found.append((m.start(), val))
    for m in re.finditer(r"\b(?:last|past|previous)\s+(\d{1,3})\s+days?\b", t):
        found.append((m.start(), {"period": f"last_{int(m.group(1))}_days"}))
    for m in re.finditer(r"\b(?:last|past|previous)\s+(\d{1,2})\s+months?\b", t):
        n = int(m.group(1))
        found.append((m.start(), {"start_date": add_months(today.replace(day=1), -(n - 1)).isoformat(),
                                  "end_date": today.isoformat()}))
    month_re = r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b\.?\s*(\d{4})?"
    for m in re.finditer(month_re, t):
        word = m.group(1)
        if word == "may" and not m.group(2) and re.search(r"\bmay (i|we|you)\b", t):
            continue
        mon = MONTHS[word]
        year = int(m.group(2)) if m.group(2) else (today.year if mon <= today.month else today.year - 1)
        found.append((m.start(), {"period": f"{year}-{mon:02d}"}))
    for m in re.finditer(r"\b(?:in|for|of|year)\s+(20\d{2})\b", t):
        if not re.search(r"(" + "|".join(MONTHS) + r")\s*\.?\s*" + m.group(1), t):
            found.append((m.start(), {"period": m.group(1)}))
    for m in re.finditer(r"\b(20\d{2}-\d{2}-\d{2})\s*(?:to|-|until|and)\s*(20\d{2}-\d{2}-\d{2})\b", t):
        found.append((m.start(), {"start_date": m.group(1), "end_date": m.group(2)}))
    found.sort(key=lambda x: x[0])
    out: list[dict] = []
    for _, v in found:
        if v not in out:
            out.append(v)
    return out


class RulesEngine:
    def __init__(self, ctx: ToolContext):
        self.ctx = ctx
        self.a = ctx.analytics
        self.cur = self.a.currency

    # ------------------------------------------------------------ entities
    def _entities(self, text: str) -> dict:
        t = " " + re.sub(r"[^a-z0-9&' ]+", " ", text.lower()) + " "
        db = self.a.db
        out: dict[str, list[str]] = {}

        def scan(kind: str, names: list[str], allow_first_name=False):
            hits = []
            for n in sorted(names, key=len, reverse=True):
                ln = n.lower()
                if f" {ln} " in t or f" {ln}'s " in t:
                    if not any(ln in h.lower() for h in hits):
                        hits.append(n)
            if allow_first_name and not hits:
                firsts: dict[str, list[str]] = {}
                for n in names:
                    firsts.setdefault(n.split()[0].lower(), []).append(n)
                for f, full in firsts.items():
                    if len(f) > 2 and (f" {f} " in t or f" {f}'s " in t):
                        hits.extend(full)  # several matches -> analytics asks to clarify
                        if len(full) > 1:
                            out.setdefault("_ambiguous", []).append(f)
            if hits:
                out[kind] = hits

        scan("team", [x.name for x in db.scalars(select(Team))])
        scan("salesperson", [x.name for x in db.scalars(select(Salesperson))], allow_first_name=True)
        scan("product", [x.name for x in db.scalars(select(Product))])
        scan("customer", [x.name for x in db.scalars(select(Customer))])
        cats = [c for c in db.scalars(select(Product.category).distinct()) if c]
        scan("category", cats)
        return out

    # --------------------------------------------------------------- parse
    def parse(self, q: str, prev: dict | None) -> Parsed:
        t = q.lower()
        p = Parsed()
        periods = _period_from(q, self.a.today)
        ents = self._entities(q)
        if ents.pop("_ambiguous", None):
            p.intent = "ambiguous"
        p.filters = ents

        has = lambda *ws: any(re.search(r"\b" + w + r"\b", t) for w in ws)  # noqa: E731
        if has("lowest", "worst", "bottom", "least", "weakest", "poorest"):
            p.sort = "asc"
        m = re.search(r"\btop\s+(\d{1,3})\b|\bbottom\s+(\d{1,3})\b", t)
        if m:
            p.limit = int(m.group(1) or m.group(2))
        if has("orders?", "order count", "number of orders"):
            p.metric = "orders"
        if has("units?", "quantity", "volume", "pieces"):
            p.metric = "units"
        if has("aov", "average order", "avg order", "average order value"):
            p.metric = "avg_order_value"

        dim = None
        if has("salespersons?", "sales ?persons?", "salespeople", "sales ?people", "reps?", "who",
               "employees?", "sales ?executives?", "sales ?man", "salesmen", "performers?", "each person"):
            dim = "salesperson"
        if has("products?", "items?", "skus?") and not p.filters.get("product"):
            dim = "product"
        if has("categor(y|ies)", "product groups?"):
            dim = "category"
        if has("customers?", "clients?", "accounts?", "buyers?") and not p.filters.get("customer"):
            dim = "customer" if not has("how many customers", "number of customers") else dim
        if has("teams?", "regions?", "divisions?", "branches") and not p.filters.get("team"):
            dim = "team"
        if has("cit(y|ies)"):
            dim = "city"

        if p.intent == "ambiguous":
            pass
        elif has("forecasts?", "predict(ion)?", "projections?", "projected", "expected", "outlook", "estimate"):
            p.intent = "forecast"
        elif has("targets?", "quota", "achievement", "achieved", "below target", "behind", "goal"):
            p.intent = "targets"
            p.below = has("below", "under", "behind", "miss(ed|ing)?", "not (met|achieved|reach(ed)?)", "short")
            p.level = "team" if dim == "team" else ("salesperson" if dim == "salesperson" or p.below else None)
            if p.level is None:
                p.level = "salesperson" if p.filters.get("salesperson") else (
                    "team" if p.filters.get("team") else "company")
        elif has("compare", "comparison", "vs", "versus", "compared", "against") or len(periods) >= 2:
            p.intent = "compare"
            p.group_by = dim if dim in ("salesperson", "team", "product", "category", "customer") else None
        elif has("growth", "grow", "grew", "increase", "decline", "trend", "over time", "daily", "weekly",
                 "monthly", "yearly", "annual", "day by day", "per day", "each day", "per month",
                 "each month", "by month", "by day", "by week", "per week", "quarterly"):
            p.intent = "trend"
            if has("daily", "per day", "each day", "by day", "day by day"):
                p.granularity = "day"
            elif has("weekly", "per week", "by week", "each week"):
                p.granularity = "week"
            elif has("quarterly", "by quarter", "per quarter"):
                p.granularity = "quarter"
            elif has("yearly", "annual", "by year", "per year"):
                p.granularity = "year"
            else:
                p.granularity = "month"
            if dim and has("top", "best", "highest", "most", "rank", "ranking", "each", "by", "per") \
                    and p.granularity != "month" and not has("growth"):
                p.intent = "breakdown"
                p.group_by = dim
        elif dim and (has("top", "best", "highest", "most", "biggest", "largest", "leading", "rank", "ranking",
                          "each", "every", "per", "by", "which", "who", "lowest", "worst", "bottom", "least",
                          "breakdown", "performance", "list", "all")):
            p.intent = "breakdown"
            p.group_by = dim
        elif has("sales", "revenue", "sold", "turnover", "income", "orders?", "how much", "total", "aov",
                 "average order", "customers", "performance", "units", "summary", "kpis?", "report"):
            p.intent = "summary"

        # Period
        if periods:
            p.period = periods[0]
            if len(periods) > 1:
                p.period_b = periods[1]
        if p.intent == "compare" and p.period and not p.period_b:
            pk = p.period.get("period")
            prev_map = {"this_month": "last_month", "this_week": "last_week", "today": "yesterday",
                        "this_quarter": "last_quarter", "this_year": "last_year"}
            if pk in prev_map:
                p.period_b = {"period": prev_map[pk]}

        # Follow-up handling: reuse the previous question's intent and details.
        if prev and (p.intent is None or (p.intent == "summary" and not dim and len(t.split()) <= 6
                                          and prev.get("intent") not in (None, "summary"))):
            if periods or ents or has("what about", "how about", "and", "same", "instead"):
                p.intent = prev.get("intent")
                if p.intent == "forecast" and periods:
                    p.intent = "summary"
                p.group_by = p.group_by or prev.get("group_by")
                p.granularity = p.granularity or prev.get("granularity")
                p.level = p.level or prev.get("level")
                p.below = p.below or prev.get("below", False)
                if p.metric == "revenue":
                    p.metric = prev.get("metric", "revenue")
                p.sort = prev.get("sort", p.sort) if p.sort == "desc" else p.sort
                if not periods:
                    p.period = prev.get("period")
                    p.period_b = prev.get("period_b")
                if not ents:
                    p.filters = prev.get("filters") or {}

        if p.intent in ("summary", "breakdown", "targets") and not p.period:
            p.period = {"period": "this_month"}
            p.defaulted_period = True
        if p.intent == "trend" and not p.period:
            p.period = {"period": {"day": "last_30_days", "week": "last_90_days"}.get(p.granularity or "",
                                                                                     "last_12_months")}
            p.defaulted_period = True
        if p.intent == "compare":
            if not p.period:
                p.period, p.period_b = {"period": "this_month"}, {"period": "last_month"}
                p.defaulted_period = True
            elif not p.period_b:
                p.intent = "summary"
        return p

    # ---------------------------------------------------------------- answer
    def answer(self, question: str, prev: dict | None) -> tuple[str, dict | None]:
        p = self.parse(question, prev)
        if p.intent == "ambiguous":
            return ("That name matches more than one salesperson. Please use the full name "
                    "(for example, \"Rahim Ahmed\").", prev)
        if p.intent is None:
            return (
                "I'm not sure what you'd like to know. I can answer questions like:\n"
                "- What is our total sales this month?\n- Who is our top salesperson this month?\n"
                "- Which products sold the most last month?\n- Show the monthly sales trend\n"
                "- Compare this month with last month\n- Who is below their sales target?\n"
                "- What is our sales forecast?\n\nCould you rephrase your question?",
                prev,
            )
        state = {"intent": p.intent, "period": p.period, "period_b": p.period_b, "group_by": p.group_by,
                 "granularity": p.granularity, "metric": p.metric, "sort": p.sort, "filters": p.filters,
                 "level": p.level, "below": p.below}
        f = {k: v for k, v in p.filters.items() if v}
        try:
            text = getattr(self, f"_{p.intent}")(p, f)
        except AnalyticsError as exc:
            return str(exc), prev
        if p.defaulted_period and p.intent != "forecast":
            text += "\n\n_No period was mentioned, so I used the default shown below. Ask again with a period " \
                    "(e.g. \"last month\") to change it._"
        return text, state

    def _run(self, tool: str, args: dict) -> tuple[str, dict]:
        res, err = execute_tool(self.ctx, tool, args)
        if err:
            raise AnalyticsError(res["error"])
        return res["result_id"], res

    def _show(self, rid: str, vtype: str, title: str, metrics=None):
        self.ctx.visuals.append(build_visual(self.ctx, rid, vtype, title, metrics))

    def _filters_text(self, res: dict) -> str:
        fl = [x for x in res["meta"]["filters"] if not x.startswith("None")]
        return f" ({'; '.join(fl)})" if fl else ""

    def _no_data(self, res: dict) -> str:
        rng = res["meta"]["data_available"]
        if rng["from"]:
            return (f"There are no sales records for {res['meta']['period']['label']}{self._filters_text(res)}. "
                    f"Sales data is available from {rng['from']} to {rng['to']}.")
        return "There is no sales data yet. An admin can upload sales on the Data Upload page."

    def _summary(self, p: Parsed, f: dict) -> str:
        rid, res = self._run("get_sales_summary", {**p.period, **f})
        m = res["metrics"]
        if m["order_lines"] == 0:
            return self._no_data(res)
        self._show(rid, "kpi", "Sales summary")
        label = res["meta"]["period"]["label"]
        return (
            f"**Total sales for {label}{self._filters_text(res)}: {money(m['revenue'], self.cur)}**\n\n"
            f"- Orders: {m['orders']:,}\n- Customers: {m['customers']:,}\n"
            f"- Units sold: {m['units']:,.0f}\n- Average order value: {money(m['avg_order_value'], self.cur)}\n\n"
            "How this was calculated: sum of net sales amounts (after discounts) for all order lines in the "
            "period; orders and customers are distinct counts."
        )

    def _breakdown(self, p: Parsed, f: dict) -> str:
        rid, res = self._run("get_sales_breakdown", {**p.period, **f, "group_by": p.group_by,
                                                     "metric": p.metric, "sort": p.sort, "limit": p.limit})
        rows = res["rows"]
        if not rows:
            return self._no_data(res)
        dim = p.group_by
        metric_label = {"revenue": "sales", "orders": "orders", "units": "units sold",
                        "avg_order_value": "average order value", "customers": "customers"}[p.metric]
        fmt = (lambda v: money(v, self.cur)) if p.metric in ("revenue", "avg_order_value") else (lambda v: f"{v:,.0f}")
        top = rows[0]
        word = "Lowest" if p.sort == "asc" else "Top"
        self._show(rid, "bar", f"{dim.capitalize()} by {metric_label}", [p.metric])
        self._show(rid, "table", f"{dim.capitalize()} details")
        lines = [f"**{word} {dim} by {metric_label} for {res['meta']['period']['label']}"
                 f"{self._filters_text(res)}: {top['name']} with {fmt(top[p.metric])}**", ""]
        if dim == "salesperson" and p.metric == "revenue":
            try:
                tg = self.a.targets(self.a.period(**self._pargs(p.period)),
                                    self.a.resolve_filters(salesperson=top["name"]), level="salesperson")
                if tg["rows"] and tg["rows"][0]["target"]:
                    lines.append(f"- {top['name']}'s target achievement: "
                                 f"{pct_plain(tg['rows'][0]['achievement_pct'])} of "
                                 f"{money(tg['rows'][0]['target'], self.cur)}")
            except AnalyticsError:
                pass
        for r in rows[1:4]:
            lines.append(f"- #{r['rank']} {r['name']}: {fmt(r[p.metric])}")
        lines.append(f"- {res['totals']['groups']} {dim} group(s) in total; overall sales "
                     f"{money(res['totals']['revenue'], self.cur)}")
        lines.append(f"\nHow this was calculated: {metric_label} per {dim}, ranked "
                     f"{'lowest' if p.sort == 'asc' else 'highest'} first.")
        return "\n".join(lines)

    @staticmethod
    def _pargs(pd: dict | None) -> dict:
        pd = pd or {}
        return {"period": pd.get("period"), "start_date": pd.get("start_date"), "end_date": pd.get("end_date")}

    def _trend(self, p: Parsed, f: dict) -> str:
        rid, res = self._run("get_sales_breakdown", {**p.period, **f, "group_by": p.granularity})
        rows = res["rows"]
        if not res["totals"]["revenue"]:
            return self._no_data(res)
        self._show(rid, "line" if len(rows) > 2 else "bar", f"{GRAIN_TITLE[p.granularity]} sales", ["revenue"])
        self._show(rid, "table", "Details")
        best = max(rows, key=lambda r: r["revenue"])
        g = p.granularity
        lines = [f"**{GRAIN_TITLE[g]} sales for {res['meta']['period']['label']}{self._filters_text(res)}: "
                 f"total {money(res['totals']['revenue'], self.cur)}**",
                 "", f"- Best {g}: {best['period']} ({money(best['revenue'], self.cur)})"]
        full = [r for r in rows if not r.get("partial")]
        if rows and rows[-1].get("partial"):
            lines.append(f"- {rows[-1]['period']} is in progress: {money(rows[-1]['revenue'], self.cur)} so far")
        if len(full) >= 2:
            last, prev = full[-1], full[-2]
            lines.append(f"- Latest complete {g}: {last['period']} {money(last['revenue'], self.cur)}, "
                         f"{pct(last['growth_pct'])} vs {prev['period']}")
            growths = [r["growth_pct"] for r in full[1:] if r["growth_pct"] is not None]
            if growths and g != "day":
                lines.append(f"- Average {g}-over-{g} growth across complete {g}s: "
                             f"{sum(growths) / len(growths):+.2f}%")
        lines.append(f"\nHow this was calculated: net sales summed per {p.granularity}; growth compares each "
                     f"{p.granularity} with the one before.")
        return "\n".join(lines)

    def _compare(self, p: Parsed, f: dict) -> str:
        args = {"period_a": p.period, "period_b": p.period_b, **f}
        if p.group_by:
            args["group_by"] = p.group_by
        rid, res = self._run("compare_periods", args)
        c = res["comparison"]["revenue"]
        a_l, b_l = res["period_a"]["label"], res["period_b"]["label"]
        self._show(rid, "kpi", f"{a_l} vs {b_l}")
        if p.group_by:
            self._show(rid, "bar", f"By {p.group_by}")
        else:
            self._show(rid, "bar", "Revenue comparison", ["revenue"])
        lfl = res.get("like_for_like")
        if lfl:
            lines = [f"**Sales {a_l}: {money(c['current'], self.cur)}, {pct(lfl['change_pct'])} vs the same days "
                     f"of last month ({money(lfl['previous_revenue'], self.cur)})**{self._filters_text(res)}", "",
                     f"- Full {b_l}: {money(c['previous'], self.cur)}. This month is still in progress, so the "
                     f"like-for-like figure above is the fair comparison ({pct(c['change_pct'])} vs the full month)."]
        else:
            lines = [f"**Sales {a_l}: {money(c['current'], self.cur)} vs {b_l}: {money(c['previous'], self.cur)} "
                     f"({pct(c['change_pct'])})**{self._filters_text(res)}", ""]
        o = res["comparison"]["orders"]
        lines.append(f"- Orders: {o['current']:,} vs {o['previous']:,} ({pct(o['change_pct'])})")
        aov = res["comparison"]["avg_order_value"]
        lines.append(f"- Average order value: {money(aov['current'], self.cur)} vs "
                     f"{money(aov['previous'], self.cur)} ({pct(aov['change_pct'])})")
        lines.append("\nHow this was calculated: change % = (current − previous) ÷ previous × 100.")
        return "\n".join(lines)

    def _targets(self, p: Parsed, f: dict) -> str:
        rid, res = self._run("get_target_achievement", {**p.period, **f, "level": p.level,
                                                        "only_below_target": p.below})
        rows, tot = res["rows"], res["totals"]
        label = res["meta"]["period"]["label"]
        if p.below:
            if not rows:
                return (f"Everyone with a target is at or above target (or on pace) for {label}"
                        f"{self._filters_text(res)}.")
            self._show(rid, "bar", "Below target", ["target", "actual"])
            self._show(rid, "table", "Details")
            lines = [f"**{len(rows)} {'salespeople are' if len(rows) != 1 else 'salesperson is'} below target "
                     f"(or behind pace) for {label}{self._filters_text(res)}:**", ""]
            for r in sorted(rows, key=lambda r: r.get("pace_pct") or r["achievement_pct"] or 0):
                extra = f", pace {pct_plain(r['pace_pct'])}" if r.get("pace_pct") is not None else ""
                lines.append(f"- {r['name']}: {money(r['actual'], self.cur)} of {money(r['target'], self.cur)} "
                             f"({pct_plain(r['achievement_pct'])}{extra}) — {r['status']}")
        else:
            if not tot["target"]:
                return f"No sales targets are recorded for {label}{self._filters_text(res)}."
            self._show(rid, "bar" if len(rows) > 1 else "kpi", "Target vs achievement", ["target", "actual"])
            if len(rows) > 1:
                self._show(rid, "table", "Details")
            lines = [f"**Target achievement for {label}{self._filters_text(res)}: {pct_plain(tot['achievement_pct'])}**",
                     "", f"- Actual sales: {money(tot['actual'], self.cur)}",
                     f"- Target: {money(tot['target'], self.cur)}"]
            if len(rows) == 1 and rows[0].get("pace_pct") is not None:
                lines.append(f"- Pace: {pct_plain(rows[0]['pace_pct'])} ({rows[0]['status']})")
            if len(rows) > 1:
                best = rows[0]
                lines.append(f"- Highest achievement: {best['name']} ({pct_plain(best['achievement_pct'])})")
        lines.append("\nHow this was calculated: achievement % = actual sales ÷ monthly target × 100; "
                     "pace compares against the share of the month elapsed.")
        return "\n".join(lines)

    def _forecast(self, p: Parsed, f: dict) -> str:
        rid, res = self._run("get_sales_forecast", {**f, "months_ahead": 3})
        cm = res["current_month"]
        self._show(rid, "line", "Sales forecast (estimate)")
        lines = [f"**Projected sales for {cm['month']}: {money(cm['run_rate_projection'], self.cur)} "
                 f"(estimate)**", "",
                 f"- Sales so far this month: {money(cm['sales_to_date'], self.cur)} "
                 f"({cm['days_elapsed']} of {cm['days_in_month']} days)"]
        for fc in res.get("forecast", [])[1:]:
            lines.append(f"- {fc['period']} trend forecast: {money(fc['forecast_revenue'], self.cur)} "
                         f"(range {money(fc['low'], self.cur)} – {money(fc['high'], self.cur)})")
        if cm["days_elapsed"] < 7:
            lines.append("- Note: only a few days of this month have passed, so the run-rate projection can "
                         "change a lot.")
        if res.get("model"):
            lines.append(f"\nHow this was calculated: the current month uses the run rate (sales to date ÷ days "
                         f"elapsed × days in month); later months use a linear trend fitted to the last "
                         f"{res['model']['history_months_used']} full months (R² = {res['model']['r_squared']}). "
                         "These are estimates, not actual sales.")
        else:
            lines.append("\nThere is not enough history (3+ full months) for a trend forecast.")
        return "\n".join(lines)
