"""Sales analytics engine.

This module is the single source of truth for every number shown in the app.
The dashboard, the reports page and the AI chatbot all call these functions, so
a figure is calculated the same way wherever it appears. All queries go through
the caller's ``DataScope`` (role-based row filtering).

Conventions
-----------
* Revenue = sum of ``sales.amount`` (net line amount after discount).
* Orders = number of distinct ``order_id``.
* Customers = number of distinct customers with at least one sale.
* Average order value = revenue / orders.
* Weeks start on Monday (ISO weeks).
* "this_month" / "this_year" etc. run from the start of the period to today.
"""
from __future__ import annotations

import calendar
import difflib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Iterable

import numpy as np
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from ..models import Customer, Product, Sale, Salesperson, Target, Team
from ..scope import DataScope

# ----------------------------------------------------------------------------
# Errors that should be shown to the user (or to Claude) verbatim
# ----------------------------------------------------------------------------


class AnalyticsError(Exception):
    """A user-facing problem with the request (bad period, unknown name ...)."""


class AccessDenied(AnalyticsError):
    pass


class AmbiguousEntity(AnalyticsError):
    def __init__(self, kind: str, query: str, candidates: list[str]):
        self.kind, self.query, self.candidates = kind, query, candidates
        super().__init__(
            f"'{query}' matches several {kind}s: {', '.join(candidates)}. Please specify which one."
        )


class EntityNotFound(AnalyticsError):
    def __init__(self, kind: str, query: str, suggestions: list[str]):
        self.kind, self.query, self.suggestions = kind, query, suggestions
        msg = f"No {kind} named '{query}' was found in the data."
        if suggestions:
            msg += f" Did you mean: {', '.join(suggestions)}?"
        super().__init__(msg)


# ----------------------------------------------------------------------------
# Periods
# ----------------------------------------------------------------------------

PERIOD_PRESETS = [
    "today", "yesterday", "this_week", "last_week", "this_month", "last_month",
    "last_month_to_date", "this_quarter", "last_quarter", "this_year", "last_year",
    "year_to_date", "last_7_days", "last_30_days", "last_90_days", "last_12_months", "all_time",
]


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    label: str
    key: str = "custom"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def as_dict(self) -> dict:
        return {"label": self.label, "start": self.start.isoformat(), "end": self.end.isoformat(),
                "days": self.days}


def month_start(d: date) -> date:
    return d.replace(day=1)


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def _fmt(d: date) -> str:
    return d.strftime("%d %b %Y")


def resolve_period(
    today: date,
    period: str | None = None,
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    data_min: date | None = None,
) -> Period:
    """Turn a preset name or explicit dates into a concrete date range."""
    if start_date or end_date:
        try:
            s = start_date if isinstance(start_date, date) else date.fromisoformat(str(start_date)) if start_date else None
            e = end_date if isinstance(end_date, date) else date.fromisoformat(str(end_date)) if end_date else None
        except ValueError as exc:
            raise AnalyticsError(f"Invalid date: {exc}. Use YYYY-MM-DD.") from exc
        s = s or data_min or e
        e = e or today
        if s > e:
            raise AnalyticsError("start_date is after end_date.")
        if s == month_start(s) and e == month_end(s):
            label = s.strftime("%B %Y")
        elif s == e:
            label = _fmt(s)
        else:
            label = f"{_fmt(s)} – {_fmt(e)}"
        return Period(s, e, label)

    p = (period or "this_month").strip().lower().replace(" ", "_").replace("-", "_")
    # Allow "2025-03" (a month) and "2025" (a year).
    if len(p) == 7 and p[4] == "_" and p[:4].isdigit() and p[5:].isdigit():
        s = date(int(p[:4]), int(p[5:]), 1)
        return Period(s, month_end(s), s.strftime("%B %Y"), p)
    if len(p) == 4 and p.isdigit():
        y = int(p)
        return Period(date(y, 1, 1), date(y, 12, 31), str(y), p)

    t = today
    if p == "today":
        return Period(t, t, f"Today ({_fmt(t)})", p)
    if p == "yesterday":
        y = t - timedelta(days=1)
        return Period(y, y, f"Yesterday ({_fmt(y)})", p)
    if p == "this_week":
        s = t - timedelta(days=t.weekday())
        return Period(s, t, f"This week ({_fmt(s)} – {_fmt(t)})", p)
    if p == "last_week":
        s = t - timedelta(days=t.weekday() + 7)
        return Period(s, s + timedelta(days=6), f"Last week ({_fmt(s)} – {_fmt(s + timedelta(days=6))})", p)
    if p in ("this_month", "month_to_date", "mtd"):
        s = month_start(t)
        return Period(s, t, f"{t.strftime('%B %Y')} (1–{t.day}, month to date)", "this_month")
    if p == "last_month":
        s = month_start(add_months(t, -1))
        return Period(s, month_end(s), s.strftime("%B %Y"), p)
    if p == "last_month_to_date":
        s = month_start(add_months(t, -1))
        e = min(s.replace(day=min(t.day, calendar.monthrange(s.year, s.month)[1])), month_end(s))
        return Period(s, e, f"{s.strftime('%B %Y')} (1–{e.day}, same days as this month)", p)
    if p == "this_quarter":
        s = quarter_start(t)
        return Period(s, t, f"Q{(s.month - 1) // 3 + 1} {s.year} (quarter to date)", p)
    if p == "last_quarter":
        s = add_months(quarter_start(t), -3)
        e = quarter_start(t) - timedelta(days=1)
        return Period(s, e, f"Q{(s.month - 1) // 3 + 1} {s.year}", p)
    if p in ("this_year", "year_to_date", "ytd"):
        s = date(t.year, 1, 1)
        return Period(s, t, f"{t.year} (year to date)", "this_year")
    if p == "last_year":
        return Period(date(t.year - 1, 1, 1), date(t.year - 1, 12, 31), str(t.year - 1), p)
    if p.startswith("last_") and p.endswith("_days"):
        try:
            n = int(p[5:-5])
        except ValueError:
            n = 0
        if n > 0:
            s = t - timedelta(days=n - 1)
            return Period(s, t, f"Last {n} days ({_fmt(s)} – {_fmt(t)})", p)
    if p == "last_12_months":
        s = month_start(add_months(t, -11))
        return Period(s, t, f"Last 12 months ({_fmt(s)} – {_fmt(t)})", p)
    if p == "all_time":
        s = data_min or date(2000, 1, 1)
        return Period(s, t, f"All time ({_fmt(s)} – {_fmt(t)})", p)
    raise AnalyticsError(
        f"Unknown period '{period}'. Use one of {', '.join(PERIOD_PRESETS)}, 'YYYY-MM', 'YYYY', "
        "or explicit start_date/end_date."
    )


# ----------------------------------------------------------------------------
# Filters
# ----------------------------------------------------------------------------


@dataclass
class Filters:
    team_ids: list[int] = field(default_factory=list)
    salesperson_ids: list[int] = field(default_factory=list)
    product_ids: list[int] = field(default_factory=list)
    customer_ids: list[int] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)

    def apply(self, stmt):
        if self.team_ids:
            stmt = stmt.where(Sale.team_id.in_(self.team_ids))
        if self.salesperson_ids:
            stmt = stmt.where(Sale.salesperson_id.in_(self.salesperson_ids))
        if self.product_ids:
            stmt = stmt.where(Sale.product_id.in_(self.product_ids))
        if self.customer_ids:
            stmt = stmt.where(Sale.customer_id.in_(self.customer_ids))
        if self.categories:
            stmt = stmt.where(
                Sale.product_id.in_(select(Product.id).where(Product.category.in_(self.categories)))
            )
        return stmt


DIMENSIONS = ["salesperson", "team", "product", "category", "customer", "city", "segment"]
TIME_GRAINS = ["day", "week", "month", "quarter", "year"]
METRICS = ["revenue", "orders", "units", "customers", "avg_order_value"]


def _f(x: Any) -> float:
    if x is None:
        return 0.0
    return round(float(x), 2)


def _pct(num: float, den: float) -> float | None:
    if not den:
        return None
    return round(num / den * 100, 2)


def _as_list(v: str | Iterable[str] | None) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    return [x for x in v if x and str(x).strip()]


class Analytics:
    def __init__(self, db: Session, scope: DataScope, today: date | None = None, currency: str = "BDT"):
        self.db = db
        self.scope = scope
        self.today = today or date.today()
        self.currency = currency

    # ------------------------------------------------------------------ helpers
    def _base(self, *cols):
        return self.scope.apply(select(*cols).select_from(Sale))

    def data_range(self) -> tuple[date | None, date | None]:
        row = self.db.execute(self._base(func.min(Sale.sale_date), func.max(Sale.sale_date))).one()
        return row[0], row[1]

    def period(self, period: str | None = None, start_date=None, end_date=None) -> Period:
        data_min = None
        if (period or "").lower() == "all_time" or (end_date and not start_date):
            data_min = self.data_range()[0]
        return resolve_period(self.today, period, start_date, end_date, data_min)

    def meta(self, period: Period | None, filters: Filters | None, notes: list[str] | None = None) -> dict:
        lo, hi = self.data_range()
        m: dict[str, Any] = {
            "currency": self.currency,
            "access_scope": self.scope.description,
            "filters": (filters.descriptions if filters else []) or ["None (all data you can access)"],
            "data_available": {"from": lo.isoformat() if lo else None, "to": hi.isoformat() if hi else None},
            "notes": list(notes or []),
        }
        if period:
            m["period"] = period.as_dict()
            if hi and period.start > hi:
                m["notes"].append(
                    f"The latest sales record is dated {hi.isoformat()}, so there is no data for this period."
                )
            elif lo and period.end < lo:
                m["notes"].append(f"The earliest sales record is dated {lo.isoformat()}; no data for this period.")
            elif hi and period.end > hi and period.start <= hi:
                m["notes"].append(f"Data is only available up to {hi.isoformat()}.")
        return m

    # ------------------------------------------------------------- name lookup
    def _match(self, kind: str, candidates: dict[str, int], query: str) -> list[int]:
        q = query.strip().lower()
        exact = [i for n, i in candidates.items() if n.lower() == q]
        if exact:
            return exact
        partial = {n: i for n, i in candidates.items() if q in n.lower()}
        if len(partial) == 1:
            return list(partial.values())
        if len(partial) > 1:
            # "Dhaka" should match team "Dhaka" over "Dhaka North" only if exact; otherwise ask.
            words = {n: i for n, i in partial.items() if q in n.lower().split()}
            if len(words) == 1:
                return list(words.values())
            raise AmbiguousEntity(kind, query, sorted(partial)[:10])
        close = difflib.get_close_matches(query, list(candidates), n=3, cutoff=0.75)
        if len(close) == 1 and difflib.SequenceMatcher(None, q, close[0].lower()).ratio() > 0.85:
            return [candidates[close[0]]]
        raise EntityNotFound(kind, query, close)

    def resolve_filters(
        self,
        team: str | list[str] | None = None,
        salesperson: str | list[str] | None = None,
        product: str | list[str] | None = None,
        customer: str | list[str] | None = None,
        category: str | list[str] | None = None,
    ) -> Filters:
        f = Filters()
        teams = _as_list(team)
        if teams:
            all_teams = {t.name: t.id for t in self.db.scalars(select(Team))}
            for q in teams:
                for tid in self._match("team", all_teams, q):
                    if not self.scope.can_see_team(tid):
                        name = next(n for n, i in all_teams.items() if i == tid)
                        raise AccessDenied(
                            f"You do not have permission to view data for the {name} team. "
                            f"Your access: {self.scope.description}"
                        )
                    f.team_ids.append(tid)
            names = [t.name for t in self.db.scalars(select(Team).where(Team.id.in_(f.team_ids)))]
            f.descriptions.append(f"Team: {', '.join(names)}")
        people = _as_list(salesperson)
        if people:
            all_sp = {s.name: s.id for s in self.db.scalars(select(Salesperson))}
            for q in people:
                for sid in self._match("salesperson", all_sp, q):
                    sp = self.db.get(Salesperson, sid)
                    if not self.scope.can_see_salesperson(sp):
                        raise AccessDenied(
                            f"You do not have permission to view sales for {sp.name}. "
                            f"Your access: {self.scope.description}"
                        )
                    f.salesperson_ids.append(sid)
            names = [s.name for s in self.db.scalars(select(Salesperson).where(Salesperson.id.in_(f.salesperson_ids)))]
            f.descriptions.append(f"Salesperson: {', '.join(names)}")
        prods = _as_list(product)
        if prods:
            all_p = {p.name: p.id for p in self.db.scalars(select(Product))}
            all_p.update({p.sku: p.id for p in self.db.scalars(select(Product)) if p.sku})
            for q in prods:
                f.product_ids.extend(self._match("product", all_p, q))
            f.product_ids = sorted(set(f.product_ids))
            names = [p.name for p in self.db.scalars(select(Product).where(Product.id.in_(f.product_ids)))]
            f.descriptions.append(f"Product: {', '.join(names)}")
        custs = _as_list(customer)
        if custs:
            all_c = {c.name: c.id for c in self.db.scalars(select(Customer))}
            for q in custs:
                f.customer_ids.extend(self._match("customer", all_c, q))
            names = [c.name for c in self.db.scalars(select(Customer).where(Customer.id.in_(f.customer_ids)))]
            f.descriptions.append(f"Customer: {', '.join(names)}")
        cats = _as_list(category)
        if cats:
            all_cat = {c: i for i, c in enumerate(
                x for x in self.db.scalars(select(Product.category).distinct()) if x
            )}
            inv = {i: c for c, i in all_cat.items()}
            for q in cats:
                f.categories.extend(inv[i] for i in self._match("category", all_cat, q))
            f.descriptions.append(f"Category: {', '.join(f.categories)}")
        return f

    # --------------------------------------------------------------- overview
    def data_overview(self) -> dict:
        lo, hi = self.data_range()
        sp_stmt = select(Salesperson).order_by(Salesperson.name)
        teams_stmt = select(Team).order_by(Team.name)
        if self.scope.salesperson_ids is not None:
            sp_stmt = sp_stmt.where(Salesperson.id.in_(self.scope.salesperson_ids or [-1]))
            teams_stmt = teams_stmt.where(Team.id.in_(
                select(Salesperson.team_id).where(Salesperson.id.in_(self.scope.salesperson_ids or [-1]))
            ))
        elif self.scope.team_ids is not None:
            sp_stmt = sp_stmt.where(Salesperson.team_id.in_(self.scope.team_ids or [-1]))
            teams_stmt = teams_stmt.where(Team.id.in_(self.scope.team_ids or [-1]))
        teams = [{"name": t.name, "region": t.region} for t in self.db.scalars(teams_stmt)]
        people = [
            {"name": s.name, "team": s.team.name if s.team else None, "active": s.is_active}
            for s in self.db.scalars(sp_stmt)
        ]
        products = [
            {"name": p.name, "sku": p.sku, "category": p.category}
            for p in self.db.scalars(select(Product).order_by(Product.name).limit(300))
        ]
        categories = sorted(x for x in self.db.scalars(select(Product.category).distinct()) if x)
        n_rows = self.db.execute(self._base(func.count(Sale.id))).scalar_one()
        n_customers = self.db.execute(self._base(func.count(distinct(Sale.customer_id)))).scalar_one()
        target_months = self.db.execute(
            self.scope.apply_targets(select(func.min(Target.month), func.max(Target.month)))
        ).one()
        return {
            "today": self.today.isoformat(),
            "currency": self.currency,
            "access_scope": self.scope.description,
            "sales_records": n_rows,
            "data_available": {"from": lo.isoformat() if lo else None, "to": hi.isoformat() if hi else None},
            "targets_available": {
                "from": target_months[0].isoformat() if target_months[0] else None,
                "to": target_months[1].isoformat() if target_months[1] else None,
            },
            "teams": teams,
            "salespeople": people,
            "products": products,
            "product_categories": categories,
            "customers_with_sales": n_customers,
        }

    # ---------------------------------------------------------------- summary
    def _summary_numbers(self, period: Period, filters: Filters) -> dict:
        stmt = self._base(
            func.coalesce(func.sum(Sale.amount), 0),
            func.count(distinct(Sale.order_id)),
            func.coalesce(func.sum(Sale.quantity), 0),
            func.count(distinct(Sale.customer_id)),
            func.count(Sale.id),
        ).where(Sale.sale_date.between(period.start, period.end))
        rev, orders, units, customers, lines = self.db.execute(filters.apply(stmt)).one()
        rev = _f(rev)
        return {
            "revenue": rev,
            "orders": int(orders),
            "units": _f(units),
            "customers": int(customers),
            "avg_order_value": _f(rev / orders) if orders else 0.0,
            "order_lines": int(lines),
        }

    def summary(self, period: Period, filters: Filters | None = None) -> dict:
        filters = filters or Filters()
        nums = self._summary_numbers(period, filters)
        notes = []
        if nums["order_lines"] == 0:
            notes.append("No sales records match this period and these filters.")
        return {"metrics": nums, "meta": self.meta(period, filters, notes)}

    # -------------------------------------------------------------- breakdown
    def _dim_columns(self, dim: str):
        if dim == "salesperson":
            return Salesperson.id, Salesperson.name, (Salesperson, Sale.salesperson_id == Salesperson.id)
        if dim == "team":
            return Team.id, Team.name, (Team, Sale.team_id == Team.id)
        if dim == "product":
            return Product.id, Product.name, (Product, Sale.product_id == Product.id)
        if dim == "category":
            return Product.category, Product.category, (Product, Sale.product_id == Product.id)
        if dim == "customer":
            return Customer.id, Customer.name, (Customer, Sale.customer_id == Customer.id)
        if dim == "city":
            return Customer.city, Customer.city, (Customer, Sale.customer_id == Customer.id)
        if dim == "segment":
            return Customer.segment, Customer.segment, (Customer, Sale.customer_id == Customer.id)
        raise AnalyticsError(f"Cannot group by '{dim}'. Use one of: {', '.join(DIMENSIONS + TIME_GRAINS)}.")

    def breakdown(
        self,
        period: Period,
        filters: Filters | None = None,
        group_by: str = "salesperson",
        metric: str = "revenue",
        sort: str = "desc",
        limit: int | None = 10,
    ) -> dict:
        filters = filters or Filters()
        if group_by in TIME_GRAINS:
            return self.trend(period, filters, group_by)
        if metric not in METRICS:
            raise AnalyticsError(f"Unknown metric '{metric}'. Use one of: {', '.join(METRICS)}.")
        key_col, label_col, (join_model, on) = self._dim_columns(group_by)
        stmt = (
            self._base(
                key_col,
                label_col,
                func.coalesce(func.sum(Sale.amount), 0),
                func.count(distinct(Sale.order_id)),
                func.coalesce(func.sum(Sale.quantity), 0),
                func.count(distinct(Sale.customer_id)),
            )
            .outerjoin(join_model, on)  # keep sales with no team (files without a Team column)
            .where(Sale.sale_date.between(period.start, period.end))
            .group_by(key_col, label_col)
        )
        rows = self.db.execute(filters.apply(stmt)).all()
        total_rev = sum(_f(r[2]) for r in rows)
        out = []
        for key, label, rev, orders, units, custs in rows:
            rev = _f(rev)
            out.append({
                "name": label if label is not None else ("No team" if group_by == "team" else "(not set)"),
                "revenue": rev,
                "orders": int(orders),
                "units": _f(units),
                "customers": int(custs),
                "avg_order_value": _f(rev / orders) if orders else 0.0,
                "share_of_revenue_pct": _pct(rev, total_rev),
            })
        out.sort(key=lambda r: (r[metric], r["name"]), reverse=(sort != "asc"))
        for i, r in enumerate(out, 1):
            r["rank"] = i
        total_groups = len(out)
        notes = [f"Ranked by {metric.replace('_', ' ')} ({'highest' if sort != 'asc' else 'lowest'} first)."]
        if limit and total_groups > limit:
            out = out[:limit]
            notes.append(f"Showing top {limit} of {total_groups} {group_by} groups.")
        if not out:
            notes.append("No sales records match this period and these filters.")
        return {
            "group_by": group_by,
            "metric": metric,
            "rows": out,
            "totals": {"revenue": _f(total_rev), "groups": total_groups},
            "meta": self.meta(period, filters, notes),
        }

    # ------------------------------------------------------------------ trend
    @staticmethod
    def _bucket(d: date, grain: str) -> date:
        if grain == "day":
            return d
        if grain == "week":
            return d - timedelta(days=d.weekday())
        if grain == "month":
            return d.replace(day=1)
        if grain == "quarter":
            return quarter_start(d)
        return date(d.year, 1, 1)

    @staticmethod
    def _bucket_label(b: date, grain: str) -> str:
        if grain == "day":
            return b.isoformat()
        if grain == "week":
            return f"Week of {b.isoformat()}"
        if grain == "month":
            return b.strftime("%b %Y")
        if grain == "quarter":
            return f"Q{(b.month - 1) // 3 + 1} {b.year}"
        return str(b.year)

    @staticmethod
    def _next_bucket(b: date, grain: str) -> date:
        if grain == "day":
            return b + timedelta(days=1)
        if grain == "week":
            return b + timedelta(days=7)
        if grain == "month":
            return add_months(b, 1)
        if grain == "quarter":
            return add_months(b, 3)
        return date(b.year + 1, 1, 1)

    def trend(self, period: Period, filters: Filters | None = None, granularity: str = "day") -> dict:
        filters = filters or Filters()
        if granularity not in TIME_GRAINS:
            raise AnalyticsError(f"granularity must be one of {', '.join(TIME_GRAINS)}")
        if granularity == "day" and period.days > 400:
            raise AnalyticsError("Daily trend is limited to 400 days; use week or month granularity.")
        # Aggregate per day in SQL (portable across SQLite / PostgreSQL), roll up in Python.
        stmt = (
            self._base(
                Sale.sale_date,
                func.coalesce(func.sum(Sale.amount), 0),
                func.coalesce(func.sum(Sale.quantity), 0),
            )
            .where(Sale.sale_date.between(period.start, period.end))
            .group_by(Sale.sale_date)
        )
        rev: dict[date, float] = defaultdict(float)
        units: dict[date, float] = defaultdict(float)
        for d, r, u in self.db.execute(filters.apply(stmt)):
            b = self._bucket(d, granularity)
            rev[b] += float(r)
            units[b] += float(u)
        # Distinct orders/customers must be counted per bucket, not summed per day.
        ord_stmt = (
            self._base(Sale.sale_date, Sale.order_id, Sale.customer_id)
            .where(Sale.sale_date.between(period.start, period.end))
            .distinct()
        )
        orders: dict[date, set] = defaultdict(set)
        custs: dict[date, set] = defaultdict(set)
        for d, oid, cid in self.db.execute(filters.apply(ord_stmt)):
            b = self._bucket(d, granularity)
            orders[b].add(oid)
            custs[b].add(cid)

        rows = []
        b = self._bucket(period.start, granularity)
        prev = None
        while b <= period.end:
            r = round(rev.get(b, 0.0), 2)
            n = len(orders.get(b, ()))
            bucket_end = min(self._next_bucket(b, granularity) - timedelta(days=1), period.end)
            row = {
                "period": self._bucket_label(b, granularity),
                "start": max(b, period.start).isoformat(),
                "end": bucket_end.isoformat(),
                "revenue": r,
                "orders": n,
                "units": round(units.get(b, 0.0), 2),
                "customers": len(custs.get(b, ())),
                "avg_order_value": round(r / n, 2) if n else 0.0,
                "partial": bucket_end < (self._next_bucket(b, granularity) - timedelta(days=1)) or b < period.start,
            }
            row["growth_pct"] = _pct(r - prev, prev) if prev else None
            prev = r
            rows.append(row)
            b = self._next_bucket(b, granularity)
        notes = [f"Grouped by {granularity}; growth_pct compares each {granularity} with the previous one."]
        if any(r["partial"] for r in rows):
            notes.append("Buckets marked partial do not cover a full " + granularity + " (period boundary).")
        total = round(sum(r["revenue"] for r in rows), 2)
        if total == 0:
            notes.append("No sales records match this period and these filters.")
        return {
            "group_by": granularity,
            "rows": rows,
            "totals": {"revenue": total, "orders": sum(len(v) for v in orders.values())},
            "meta": self.meta(period, filters, notes),
        }

    # ---------------------------------------------------------------- compare
    def compare(
        self, a: Period, b: Period, filters: Filters | None = None, group_by: str | None = None
    ) -> dict:
        filters = filters or Filters()
        sa, sb = self._summary_numbers(a, filters), self._summary_numbers(b, filters)
        changes = {
            k: {
                "current": sa[k],
                "previous": sb[k],
                "change": round(sa[k] - sb[k], 2),
                "change_pct": _pct(sa[k] - sb[k], sb[k]),
            }
            for k in ("revenue", "orders", "units", "customers", "avg_order_value")
        }
        notes = []
        if a.key == "this_month" and a.end < month_end(a.start):
            notes.append(
                f"The current month is in progress ({a.days} of {month_end(a.start).day} days). "
                "A like-for-like comparison against the same days of the previous month is included."
            )
        result: dict[str, Any] = {
            "period_a": a.as_dict(),
            "period_b": b.as_dict(),
            "comparison": changes,
        }
        if a.key == "this_month" and b.key == "last_month" and a.end < month_end(a.start):
            lfl = resolve_period(self.today, "last_month_to_date")
            s_lfl = self._summary_numbers(lfl, filters)
            result["like_for_like"] = {
                "period": lfl.as_dict(),
                "previous_revenue": s_lfl["revenue"],
                "current_revenue": sa["revenue"],
                "change_pct": _pct(sa["revenue"] - s_lfl["revenue"], s_lfl["revenue"]),
                "comparison": {
                    k: {"current": sa[k], "previous": s_lfl[k], "change": round(sa[k] - s_lfl[k], 2),
                        "change_pct": _pct(sa[k] - s_lfl[k], s_lfl[k])}
                    for k in ("revenue", "orders", "units", "customers", "avg_order_value")
                },
            }
        if group_by:
            ba = {r["name"]: r for r in self.breakdown(a, filters, group_by, limit=None)["rows"]}
            bb = {r["name"]: r for r in self.breakdown(b, filters, group_by, limit=None)["rows"]}
            rows = []
            for name in sorted(set(ba) | set(bb)):
                cur = ba.get(name, {}).get("revenue", 0.0)
                prv = bb.get(name, {}).get("revenue", 0.0)
                rows.append({
                    "name": name,
                    "current_revenue": cur,
                    "previous_revenue": prv,
                    "change": round(cur - prv, 2),
                    "change_pct": _pct(cur - prv, prv),
                })
            rows.sort(key=lambda r: r["current_revenue"], reverse=True)
            result["rows"] = rows
            result["group_by"] = group_by
        notes.append("change_pct = (current − previous) / previous × 100.")
        result["meta"] = self.meta(a, filters, notes)
        result["meta"]["compared_with"] = b.as_dict()
        return result

    # ---------------------------------------------------------------- targets
    def _months_in(self, period: Period) -> list[date]:
        out, m = [], month_start(period.start)
        while m <= period.end:
            out.append(m)
            m = add_months(m, 1)
        return out

    def targets(
        self,
        period: Period,
        filters: Filters | None = None,
        level: str = "salesperson",
        only_below_target: bool = False,
    ) -> dict:
        """Target vs achievement. Targets are monthly; every month overlapping the period counts."""
        filters = filters or Filters()
        if level not in ("salesperson", "team", "company"):
            raise AnalyticsError("level must be salesperson, team or company")
        months = self._months_in(period)
        notes = [
            "Targets are monthly. The target is the sum of monthly targets for every month in the period: "
            + ", ".join(m.strftime("%b %Y") for m in months) + ".",
            "achievement_pct = actual sales / target × 100.",
        ]
        # Pro-rate for in-progress periods so users can see whether they are on pace.
        elapsed_fraction = None
        if period.end >= self.today >= period.start:
            total_days = sum(calendar.monthrange(m.year, m.month)[1] for m in months)
            elapsed = (self.today - months[0]).days + 1
            elapsed_fraction = min(1.0, elapsed / total_days)
            notes.append(
                f"The period is in progress ({elapsed} of {total_days} days elapsed). "
                "pace_pct = actual / (target × elapsed share) × 100 shows whether sales are on track."
            )

        sp_targets: dict[int, float] = defaultdict(float)
        team_targets: dict[int, float] = defaultdict(float)
        tstmt = self.scope.apply_targets(select(Target).where(Target.month.in_(months)))
        for t in self.db.scalars(tstmt):
            if t.salesperson_id:
                sp_targets[t.salesperson_id] += float(t.amount)
            elif t.team_id:
                team_targets[t.team_id] += float(t.amount)

        if self.scope.salesperson_ids is not None and level != "salesperson":
            # A salesperson only sees their own sales; comparing them with a team/company target would mislead.
            notes.append("Shown at salesperson level because your access covers your own sales only.")
            level = "salesperson"
        if level == "salesperson" or filters.salesperson_ids:
            level = "salesperson"
            stmt = self._base(Sale.salesperson_id, func.coalesce(func.sum(Sale.amount), 0)).where(
                Sale.sale_date.between(period.start, period.end)
            ).group_by(Sale.salesperson_id)
            actual = {k: _f(v) for k, v in self.db.execute(filters.apply(stmt))}
            sp_q = select(Salesperson)
            if self.scope.salesperson_ids is not None:
                sp_q = sp_q.where(Salesperson.id.in_(self.scope.salesperson_ids or [-1]))
            if self.scope.team_ids is not None:
                sp_q = sp_q.where(Salesperson.team_id.in_(self.scope.team_ids or [-1]))
            if filters.salesperson_ids:
                sp_q = sp_q.where(Salesperson.id.in_(filters.salesperson_ids))
            if filters.team_ids:
                sp_q = sp_q.where(Salesperson.team_id.in_(filters.team_ids))
            entities = [(s.id, s.name, s.team.name if s.team else None) for s in self.db.scalars(sp_q)]
            rows = []
            for sid, name, team in entities:
                tgt = round(sp_targets.get(sid, 0.0), 2)
                act = actual.get(sid, 0.0)
                if not tgt and not act:
                    continue
                rows.append(self._target_row(name, act, tgt, elapsed_fraction, team=team))
        else:
            stmt = self._base(Sale.team_id, func.coalesce(func.sum(Sale.amount), 0)).where(
                Sale.sale_date.between(period.start, period.end)
            ).group_by(Sale.team_id)
            actual = {k: _f(v) for k, v in self.db.execute(filters.apply(stmt))}
            team_q = select(Team)
            if self.scope.team_ids is not None:
                team_q = team_q.where(Team.id.in_(self.scope.team_ids or [-1]))
            if self.scope.salesperson_ids is not None:
                team_q = team_q.where(Team.id.in_(
                    select(Salesperson.team_id).where(Salesperson.id.in_(self.scope.salesperson_ids or [-1]))
                ))
            if filters.team_ids:
                team_q = team_q.where(Team.id.in_(filters.team_ids))
            rows = []
            used_member_sum = []
            for team in self.db.scalars(team_q):
                if team.id in team_targets:
                    tgt = team_targets[team.id]
                else:
                    members = [s.id for s in team.salespeople]
                    tgt = sum(sp_targets.get(m, 0.0) for m in members)
                    if tgt:
                        used_member_sum.append(team.name)
                act = actual.get(team.id, 0.0)
                if not tgt and not act:
                    continue
                rows.append(self._target_row(team.name, act, round(tgt, 2), elapsed_fraction))
            if used_member_sum:
                notes.append(
                    "No team-level target was set for " + ", ".join(used_member_sum)
                    + "; the team target is the sum of its members' targets."
                )
            if level == "company":
                tgt = round(sum(r["target"] for r in rows), 2)
                act = round(sum(r["actual"] for r in rows), 2)
                rows = [self._target_row("Company total" if self.scope.unrestricted else "Your scope total",
                                         act, tgt, elapsed_fraction)]
        if only_below_target:
            rows = [r for r in rows if r["status"] in ("below target", "behind pace")]
            notes.append("Only showing entries below target (or behind pace for in-progress periods).")
        rows.sort(key=lambda r: (r["achievement_pct"] is None, -(r["achievement_pct"] or 0)))
        if not any(r["target"] for r in rows):
            notes.append("No targets are recorded for this period. Admins can add them on the Targets page.")
        totals_t = round(sum(r["target"] for r in rows), 2)
        totals_a = round(sum(r["actual"] for r in rows), 2)
        return {
            "level": level,
            "rows": rows,
            "totals": {"target": totals_t, "actual": totals_a, "achievement_pct": _pct(totals_a, totals_t)},
            "meta": self.meta(period, filters, notes),
        }

    @staticmethod
    def _target_row(name: str, actual: float, target: float, elapsed_fraction: float | None, team=None) -> dict:
        ach = _pct(actual, target)
        row = {"name": name, "target": target, "actual": round(actual, 2),
               "gap": round(target - actual, 2), "achievement_pct": ach}
        if team is not None:
            row["team"] = team
        if not target:
            row["status"] = "no target set"
        elif elapsed_fraction is not None and elapsed_fraction < 1:
            pace = _pct(actual, target * elapsed_fraction)
            row["pace_pct"] = pace
            row["status"] = "target met" if ach >= 100 else ("on pace" if pace >= 100 else "behind pace")
        else:
            row["status"] = "target met" if ach >= 100 else "below target"
        return row

    # --------------------------------------------------------------- forecast
    def forecast(self, filters: Filters | None = None, months_ahead: int = 3, history_months: int = 12) -> dict:
        filters = filters or Filters()
        months_ahead = max(1, min(int(months_ahead), 12))
        cur = month_start(self.today)
        hist_start = add_months(cur, -history_months)
        hist = self.trend(Period(hist_start, cur - timedelta(days=1), "history"), filters, "month")["rows"]
        # Drop leading empty months (before the data starts).
        while hist and hist[0]["revenue"] == 0:
            hist.pop(0)
        notes = []
        mtd = self._summary_numbers(Period(cur, self.today, "mtd"), filters)["revenue"]
        dim = calendar.monthrange(cur.year, cur.month)[1]
        run_rate = round(mtd / self.today.day * dim, 2)
        result: dict[str, Any] = {
            "current_month": {
                "month": cur.strftime("%B %Y"),
                "sales_to_date": mtd,
                "days_elapsed": self.today.day,
                "days_in_month": dim,
                "run_rate_projection": run_rate,
            },
            "history": [{"period": h["period"], "revenue": h["revenue"]} for h in hist],
        }
        notes.append(
            "Current-month projection uses the run rate: sales to date ÷ days elapsed × days in month."
        )
        if len(hist) < 3:
            notes.append("Fewer than 3 full months of history, so a trend forecast is not possible.")
            result["forecast"] = []
        else:
            y = np.array([h["revenue"] for h in hist], dtype=float)
            x = np.arange(len(y), dtype=float)
            slope, intercept = np.polyfit(x, y, 1)
            fitted = slope * x + intercept
            ss_res = float(((y - fitted) ** 2).sum())
            ss_tot = float(((y - y.mean()) ** 2).sum())
            r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
            resid_sd = float(np.sqrt(ss_res / max(1, len(y) - 2)))
            fc = []
            for i in range(months_ahead):
                xi = len(y) + i
                val = max(0.0, slope * xi + intercept)
                m = add_months(cur, i)
                fc.append({
                    "period": m.strftime("%b %Y"),
                    "forecast_revenue": round(val, 2),
                    "low": round(max(0.0, val - 1.96 * resid_sd), 2),
                    "high": round(val + 1.96 * resid_sd, 2),
                })
            result["forecast"] = fc
            result["model"] = {
                "method": "Linear trend on monthly revenue",
                "history_months_used": len(y),
                "monthly_trend": round(float(slope), 2),
                "r_squared": round(r2, 3),
            }
            notes.append(
                f"Trend forecast: least-squares line fitted to the last {len(y)} full months of revenue "
                f"(R² = {r2:.2f}); low/high is an approximate 95% band. Forecasts are estimates, not actual sales."
            )
        result["meta"] = self.meta(Period(hist_start, self.today, "forecast basis"), filters, notes)
        return result

    # ------------------------------------------------------------- dashboard
    def dashboard(self) -> dict:
        this_m = resolve_period(self.today, "this_month")
        last_m = resolve_period(self.today, "last_month")
        lfl = resolve_period(self.today, "last_month_to_date")
        cur = self._summary_numbers(this_m, Filters())
        prev_lfl = self._summary_numbers(lfl, Filters())
        prev_full = self._summary_numbers(last_m, Filters())
        own_only = self.scope.salesperson_ids is not None
        tgt = self.targets(this_m, level="salesperson" if own_only else "company")
        top_sp = self.breakdown(this_m, group_by="salesperson", limit=5)["rows"]
        top_prod = self.breakdown(this_m, group_by="product", limit=5)["rows"]
        today_p = resolve_period(self.today, "today")
        return {
            "period": this_m.as_dict(),
            "kpis": {
                **cur,
                "today_revenue": self._summary_numbers(today_p, Filters())["revenue"],
                "last_month_revenue": prev_full["revenue"],
                "growth_pct_vs_last_month_same_days": _pct(cur["revenue"] - prev_lfl["revenue"], prev_lfl["revenue"]),
                "monthly_target": tgt["totals"]["target"],
                "target_achievement_pct": tgt["totals"]["achievement_pct"],
            },
            "top_salespeople": top_sp,
            "top_products": top_prod,
            "daily_trend": self.trend(resolve_period(self.today, "last_30_days"), Filters(), "day")["rows"],
            "monthly_trend": self.trend(resolve_period(self.today, "last_12_months"), Filters(), "month")["rows"],
            "category_mix": self.breakdown(this_m, group_by="category", limit=None)["rows"],
            # A salesperson only sees their own sales, so a team-level comparison would be misleading.
            "team_performance": [] if own_only else self.targets(this_m, level="team")["rows"],
            "meta": self.meta(this_m, Filters(), [
                "Growth compares month-to-date with the same days of last month."]),
        }


def decimal_to_float(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, dict):
        return {k: decimal_to_float(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [decimal_to_float(v) for v in obj]
    return obj
