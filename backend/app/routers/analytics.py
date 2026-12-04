"""Dashboard, reports and team performance endpoints (all role-scoped)."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..ai.tools import ToolContext, build_visual, label
from ..database import get_db
from ..deps import get_scope
from ..scope import DataScope
from ..services.analytics import Analytics, AnalyticsError
from ..services.settings_store import get_currency

router = APIRouter(prefix="/api", tags=["analytics"])

REPORT_TYPES = {
    "summary": ("summary", None),
    "daily": ("trend", "day"), "weekly": ("trend", "week"), "monthly": ("trend", "month"),
    "quarterly": ("trend", "quarter"), "yearly": ("trend", "year"),
    "salesperson": ("breakdown", "salesperson"), "product": ("breakdown", "product"),
    "team": ("breakdown", "team"), "customer": ("breakdown", "customer"),
    "category": ("breakdown", "category"), "city": ("breakdown", "city"),
    "target_salesperson": ("targets", "salesperson"), "target_team": ("targets", "team"),
    "target_company": ("targets", "company"),
}


def analytics_for(db: Session, scope: DataScope) -> Analytics:
    return Analytics(db, scope, currency=get_currency(db))


def _err(exc: AnalyticsError):
    raise HTTPException(status_code=403 if exc.__class__.__name__ == "AccessDenied" else 400, detail=str(exc))


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), scope: DataScope = Depends(get_scope)):
    return analytics_for(db, scope).dashboard()


@router.get("/options")
def options(db: Session = Depends(get_db), scope: DataScope = Depends(get_scope)):
    return analytics_for(db, scope).data_overview()


def run_report(db: Session, scope: DataScope, type: str, period: str | None, start_date: str | None,
               end_date: str | None, team, salesperson, product, customer, category, limit: int):
    if type not in REPORT_TYPES:
        raise HTTPException(400, f"Unknown report type. Use one of: {', '.join(REPORT_TYPES)}")
    a = analytics_for(db, scope)
    kind, arg = REPORT_TYPES[type]
    try:
        p = a.period(period, start_date, end_date)
        f = a.resolve_filters(team=team, salesperson=salesperson, product=product, customer=customer,
                              category=category)
        if kind == "summary":
            res = a.summary(p, f)
        elif kind == "trend":
            res = a.trend(p, f, arg)
        elif kind == "breakdown":
            res = a.breakdown(p, f, arg, limit=limit)
        else:
            res = a.targets(p, f, level=arg)
    except AnalyticsError as exc:
        _err(exc)
    ctx = ToolContext(analytics=a)
    rid = ctx.store(kind, res)
    if kind == "summary":
        visuals = [build_visual(ctx, rid, "kpi", "Summary")]
    elif kind == "trend":
        visuals = [build_visual(ctx, rid, "line" if len(res["rows"]) > 2 else "bar", "Sales trend"),
                   build_visual(ctx, rid, "table", "Report")]
    elif kind == "breakdown":
        visuals = [build_visual(ctx, rid, "bar", f"Sales by {arg}"),
                   build_visual(ctx, rid, "table", "Report")]
        if arg in ("category", "team") and res["rows"]:
            visuals.insert(1, build_visual(ctx, rid, "pie", "Share of revenue"))
    else:
        visuals = [build_visual(ctx, rid, "bar", "Target vs achievement"),
                   build_visual(ctx, rid, "table", "Report")]
    return res, visuals


@router.get("/reports")
def report(
    type: str = "summary", period: str | None = "this_month", start_date: str | None = None,
    end_date: str | None = None, team: list[str] | None = Query(None), salesperson: list[str] | None = Query(None),
    product: list[str] | None = Query(None), customer: list[str] | None = Query(None),
    category: list[str] | None = Query(None), limit: int = 50,
    db: Session = Depends(get_db), scope: DataScope = Depends(get_scope),
):
    res, visuals = run_report(db, scope, type, period, start_date, end_date, team, salesperson, product,
                              customer, category, min(max(limit, 1), 500))
    return {"type": type, "result": res, "visuals": visuals}


@router.get("/reports/export")
def export_report(
    type: str = "summary", period: str | None = "this_month", start_date: str | None = None,
    end_date: str | None = None, team: list[str] | None = Query(None), salesperson: list[str] | None = Query(None),
    product: list[str] | None = Query(None), customer: list[str] | None = Query(None),
    category: list[str] | None = Query(None),
    db: Session = Depends(get_db), scope: DataScope = Depends(get_scope),
):
    res, _ = run_report(db, scope, type, period, start_date, end_date, team, salesperson, product, customer,
                        category, 500)
    buf = io.StringIO()
    w = csv.writer(buf)
    meta = res["meta"]
    w.writerow([f"Report: {type}"])
    w.writerow([f"Period: {meta['period']['label']} ({meta['period']['start']} to {meta['period']['end']})"])
    w.writerow([f"Filters: {'; '.join(meta['filters'])}"])
    w.writerow([f"Access scope: {meta['access_scope']}"])
    w.writerow([f"Currency: {meta['currency']}"])
    w.writerow([])
    if "rows" in res:
        rows = res["rows"]
        if rows:
            keys = [k for k in rows[0] if k not in ("partial",)]
            w.writerow([label(k) for k in keys])
            for r in rows:
                w.writerow([r.get(k) for k in keys])
    else:
        w.writerow(["Metric", "Value"])
        for k, v in res["metrics"].items():
            w.writerow([label(k), v])
    filename = f"sales-report-{type}-{meta['period']['start']}-{meta['period']['end']}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/performance")
def performance(period: str | None = "this_month", start_date: str | None = None, end_date: str | None = None,
                team: str | None = None, db: Session = Depends(get_db), scope: DataScope = Depends(get_scope)):
    a = analytics_for(db, scope)
    try:
        p = a.period(period, start_date, end_date)
        f = a.resolve_filters(team=team)
        people = a.targets(p, f, level="salesperson")
        sales = {r["name"]: r for r in a.breakdown(p, f, "salesperson", limit=None)["rows"]}
        for r in people["rows"]:
            s = sales.get(r["name"], {})
            r.update(orders=s.get("orders", 0), customers=s.get("customers", 0),
                     avg_order_value=s.get("avg_order_value", 0.0), rank=s.get("rank"))
        teams = a.targets(p, f, level="team") if scope.salesperson_ids is None else None
    except AnalyticsError as exc:
        _err(exc)
    return {"period": p.as_dict(), "salespeople": people, "teams": teams,
            "access_scope": scope.description}
