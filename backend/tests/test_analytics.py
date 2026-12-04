"""Every analytics figure is checked against an independent pandas calculation."""
from datetime import date

import pandas as pd
import pytest
from sqlalchemy import select

from app.models import Product, Sale, Salesperson, Target, Team
from app.scope import DataScope
from app.models import Role
from app.services.analytics import AccessDenied, Analytics, AmbiguousEntity, AnalyticsError, EntityNotFound, resolve_period

ADMIN = DataScope(role=Role.admin, description="all")


@pytest.fixture()
def frame(db):
    rows = db.execute(
        select(Sale.order_id, Sale.sale_date, Sale.amount, Sale.quantity, Sale.customer_id,
               Salesperson.name.label("sp"), Team.name.label("team"), Product.name.label("product"),
               Product.category)
        .join(Salesperson, Sale.salesperson_id == Salesperson.id)
        .join(Team, Sale.team_id == Team.id)
        .join(Product, Sale.product_id == Product.id)
    ).all()
    df = pd.DataFrame(rows, columns=["order_id", "date", "amount", "qty", "customer", "sp", "team", "product",
                                     "category"])
    df["amount"] = df["amount"].astype(float)
    df["qty"] = df["qty"].astype(float)
    return df


def _slice(df, p):
    return df[(df.date >= p.start) & (df.date <= p.end)]


@pytest.mark.parametrize("period", ["this_month", "last_month", "this_year", "last_30_days", "today"])
def test_summary_matches_pandas(db, frame, period):
    a = Analytics(db, ADMIN)
    p = a.period(period)
    s = a.summary(p)["metrics"]
    d = _slice(frame, p)
    assert s["revenue"] == pytest.approx(round(d.amount.sum(), 2))
    assert s["orders"] == d.order_id.nunique()
    assert s["customers"] == d.customer.nunique()
    assert s["units"] == pytest.approx(d.qty.sum())
    if s["orders"]:
        assert s["avg_order_value"] == pytest.approx(round(d.amount.sum() / d.order_id.nunique(), 2))


@pytest.mark.parametrize("dim,col", [("salesperson", "sp"), ("team", "team"), ("product", "product"),
                                     ("category", "category")])
def test_breakdown_matches_pandas(db, frame, dim, col):
    a = Analytics(db, ADMIN)
    p = a.period("last_month")
    res = a.breakdown(p, group_by=dim, limit=None)
    expected = _slice(frame, p).groupby(col).amount.sum().round(2).sort_values(ascending=False)
    got = {r["name"]: r["revenue"] for r in res["rows"]}
    assert got == pytest.approx(expected.to_dict())
    assert res["rows"][0]["name"] == expected.index[0]
    assert sum(r["share_of_revenue_pct"] for r in res["rows"]) == pytest.approx(100, abs=0.1)


def test_breakdown_ascending_and_limit(db):
    a = Analytics(db, ADMIN)
    p = a.period("last_month")
    full = a.breakdown(p, group_by="salesperson", limit=None)["rows"]
    low = a.breakdown(p, group_by="salesperson", sort="asc", limit=3)
    assert [r["name"] for r in low["rows"]] == [r["name"] for r in full[::-1][:3]]
    assert any("top 3" in n for n in low["meta"]["notes"])


def test_monthly_trend_and_growth(db, frame):
    a = Analytics(db, ADMIN)
    p = a.period("last_12_months")
    rows = a.trend(p, granularity="month")["rows"]
    d = _slice(frame, p).copy()
    d["m"] = d.date.map(lambda x: x.strftime("%b %Y"))
    exp = d.groupby("m").amount.sum()
    for r in rows:
        assert r["revenue"] == pytest.approx(round(exp.get(r["period"], 0), 2))
    for prev, cur in zip(rows, rows[1:]):
        if prev["revenue"]:
            assert cur["growth_pct"] == pytest.approx(round((cur["revenue"] - prev["revenue"]) / prev["revenue"] * 100, 2))
    assert rows[-1]["partial"] or a.today.day == 31


def test_weekly_orders_are_distinct_per_bucket(db, frame):
    a = Analytics(db, ADMIN)
    p = a.period("last_30_days")
    rows = a.trend(p, granularity="week")["rows"]
    d = _slice(frame, p).copy()
    d["w"] = d.date.map(lambda x: (x - pd.Timedelta(days=x.weekday())).isoformat())
    exp = d.groupby("w").order_id.nunique()
    for r in rows:
        week_start = date.fromisoformat(r["start"])
        key = (week_start - pd.Timedelta(days=week_start.weekday())).isoformat()
        assert r["orders"] == exp.get(key, 0)


def test_compare_like_for_like(db, frame):
    a = Analytics(db, ADMIN)
    res = a.compare(a.period("this_month"), a.period("last_month"))
    lm = a.period("last_month")
    assert res["comparison"]["revenue"]["previous"] == pytest.approx(round(_slice(frame, lm).amount.sum(), 2))
    c = res["comparison"]["revenue"]
    if c["previous"]:
        assert c["change_pct"] == pytest.approx(round((c["current"] - c["previous"]) / c["previous"] * 100, 2))
    if a.today.day < 28:
        assert "like_for_like" in res


def test_targets_match_manual(db, frame):
    a = Analytics(db, ADMIN)
    p = a.period("last_month")
    res = a.targets(p, level="salesperson")
    sp = db.scalar(select(Salesperson).where(Salesperson.name == "Rahim Ahmed"))
    tgt = float(db.scalar(select(Target.amount).where(Target.salesperson_id == sp.id, Target.month == p.start)))
    act = round(_slice(frame, p).query("sp == 'Rahim Ahmed'").amount.sum(), 2)
    row = next(r for r in res["rows"] if r["name"] == "Rahim Ahmed")
    assert row["target"] == pytest.approx(tgt)
    assert row["actual"] == pytest.approx(act)
    assert row["achievement_pct"] == pytest.approx(round(act / tgt * 100, 2))
    below = a.targets(p, level="salesperson", only_below_target=True)["rows"]
    assert all(r["achievement_pct"] < 100 for r in below)
    assert {r["name"] for r in below} == {r["name"] for r in res["rows"] if r["achievement_pct"] < 100}
    team = a.targets(p, level="team")
    company = a.targets(p, level="company")
    assert company["totals"]["target"] == pytest.approx(sum(r["target"] for r in team["rows"]))
    assert company["totals"]["actual"] == pytest.approx(round(_slice(frame, p).amount.sum(), 2))


def test_forecast_shape(db):
    res = Analytics(db, ADMIN).forecast(months_ahead=3)
    assert len(res["forecast"]) == 3
    assert res["model"]["history_months_used"] >= 3
    cm = res["current_month"]
    assert cm["run_rate_projection"] == pytest.approx(round(cm["sales_to_date"] / cm["days_elapsed"] * cm["days_in_month"], 2))


def test_entity_resolution(db):
    a = Analytics(db, ADMIN)
    assert a.resolve_filters(team="dhaka").descriptions == ["Team: Dhaka"]
    assert a.resolve_filters(salesperson="rahim").descriptions == ["Salesperson: Rahim Ahmed"]
    with pytest.raises(EntityNotFound):
        a.resolve_filters(team="Rajshahi")
    with pytest.raises(AmbiguousEntity):
        a.resolve_filters(salesperson="Ahmed")  # Rahim Ahmed, Shakil Ahmed


def test_scope_restricts_and_denies(db):
    dhaka = db.scalar(select(Team).where(Team.name == "Dhaka"))
    ctg = db.scalar(select(Team).where(Team.name == "Chattogram"))
    mgr = Analytics(db, DataScope(role=Role.manager, team_ids=frozenset([dhaka.id]), description="Dhaka"))
    admin = Analytics(db, ADMIN)
    p = admin.period("last_month")
    assert mgr.summary(p)["metrics"]["revenue"] == admin.summary(p, admin.resolve_filters(team="Dhaka"))["metrics"]["revenue"]
    assert {r["name"] for r in mgr.breakdown(p, group_by="team")["rows"]} == {"Dhaka"}
    with pytest.raises(AccessDenied):
        mgr.resolve_filters(team="Chattogram")
    with pytest.raises(AccessDenied):
        mgr.resolve_filters(salesperson="Sabbir Rahman")
    sp = db.scalar(select(Salesperson).where(Salesperson.name == "Imran Kabir"))
    own = Analytics(db, DataScope(role=Role.salesperson, salesperson_ids=frozenset([sp.id]), description="own"))
    assert [r["name"] for r in own.breakdown(p, group_by="salesperson")["rows"]] == ["Imran Kabir"]
    assert [r["name"] for r in own.targets(p)["rows"]] == ["Imran Kabir"]
    with pytest.raises(AccessDenied):
        own.resolve_filters(team="Dhaka")
    assert ctg.id not in (mgr.scope.team_ids or set())


def test_empty_scope_sees_nothing(db):
    empty = Analytics(db, DataScope(role=Role.salesperson, salesperson_ids=frozenset(), description="none"))
    assert empty.summary(empty.period("this_year"))["metrics"]["revenue"] == 0


def test_period_presets():
    t = date(2026, 3, 15)
    assert resolve_period(t, "this_month").start == date(2026, 3, 1)
    lm = resolve_period(t, "last_month")
    assert (lm.start, lm.end) == (date(2026, 2, 1), date(2026, 2, 28))
    assert resolve_period(t, "last_month_to_date").end == date(2026, 2, 15)
    lw = resolve_period(t, "last_week")
    assert lw.start.weekday() == 0 and lw.days == 7
    assert resolve_period(t, "2025-02").end == date(2025, 2, 28)
    assert resolve_period(t, "last_quarter").start == date(2025, 10, 1)
    assert resolve_period(t, None, "2026-01-01", "2026-01-31").label == "January 2026"
    with pytest.raises(AnalyticsError):
        resolve_period(t, "someday")
    with pytest.raises(AnalyticsError):
        resolve_period(t, None, "2026-02-01", "2026-01-01")
