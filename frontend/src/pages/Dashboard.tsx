import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, Bot, ShoppingCart, Target, TrendingUp, Trophy, Users, Wallet } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import VisualView, { StatusPill } from "../components/Visual";
import { ErrorBox, MetaLine, PageHeader, Spinner } from "../components/ui";
import { fmtValue } from "../format";
import type { Meta } from "../types";

interface Row { name: string; revenue: number; share_of_revenue_pct: number; orders: number; [k: string]: unknown }
interface Dash {
  period: { label: string };
  kpis: Record<string, number | null>;
  top_salespeople: Row[]; top_products: Row[];
  daily_trend: Record<string, unknown>[]; monthly_trend: Record<string, unknown>[];
  category_mix: Row[];
  team_performance: { name: string; target: number; actual: number; achievement_pct: number | null; pace_pct?: number; status: string; [k: string]: unknown }[];
  meta: Meta;
}

function Kpi({ icon: Icon, label, value, sub, tone }: { icon: typeof Wallet; label: string; value: string; sub?: React.ReactNode; tone?: string }) {
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-slate-500">{label}</span>
        <span className={`rounded-lg p-1.5 ${tone ?? "bg-brand-50 text-brand-600"}`}><Icon size={16} /></span>
      </div>
      <div className="mt-2 truncate text-xl font-semibold text-slate-900" title={value}>{value}</div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

export default function DashboardPage() {
  const { user } = useAuth();
  const [d, setD] = useState<Dash | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { api.get<Dash>("/dashboard").then(setD).catch(setError); }, []);
  if (error) return <ErrorBox error={error} />;
  if (!d) return <Spinner />;
  const cur = d.meta.currency;
  const k = d.kpis;
  const growth = k.growth_pct_vs_last_month_same_days;
  const top = d.top_salespeople[0];
  const ach = k.target_achievement_pct;

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={`Welcome, ${user?.full_name.split(" ")[0]}`}
        subtitle={<>{d.period.label} · {user?.access_scope}</>}
        actions={<Link to="/chat" className="btn-primary"><Bot size={16} /> Ask the AI assistant</Link>} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi icon={Wallet} label="Total sales (MTD)" value={fmtValue(k.revenue, "currency", cur)}
          sub={<>Today: {fmtValue(k.today_revenue, "currency", cur)}</>} />
        <Kpi icon={ShoppingCart} label="Total orders" value={fmtValue(k.orders, "number")}
          sub={<>Avg order value {fmtValue(k.avg_order_value, "currency", cur, true)}</>} />
        <Kpi icon={Users} label="Customers" value={fmtValue(k.customers, "number")} sub="Distinct buyers this month" />
        <Kpi icon={TrendingUp} label="Growth vs last month" tone={growth !== null && growth! < 0 ? "bg-red-50 text-red-600" : "bg-emerald-50 text-emerald-600"}
          value={growth === null ? "—" : `${growth! >= 0 ? "+" : ""}${growth!.toFixed(2)}%`}
          sub={<span className="inline-flex items-center gap-1">{growth !== null && (growth! >= 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}Same days of last month</span>} />
        <Kpi icon={Target} label="Monthly target" value={k.monthly_target ? fmtValue(k.monthly_target, "currency", cur) : "Not set"}
          sub={ach !== null ? <>Achieved {ach!.toFixed(2)}%</> : "No targets for this month"} />
        <div className="card col-span-1 p-4">
          <div className="text-xs font-medium text-slate-500">Target achievement</div>
          <div className="mt-2 text-xl font-semibold">{ach === null ? "—" : `${ach!.toFixed(2)}%`}</div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={ach ?? 0}>
            <div className="h-full rounded-full bg-brand-500" style={{ width: `${Math.min(100, ach ?? 0)}%` }} />
          </div>
        </div>
        <Kpi icon={Trophy} label="Top salesperson" tone="bg-amber-50 text-amber-600" value={top?.name ?? "—"}
          sub={top ? fmtValue(top.revenue, "currency", cur) : "No sales yet"} />
        <Kpi icon={ShoppingCart} label="Top product" tone="bg-violet-50 text-violet-600" value={d.top_products[0]?.name ?? "—"}
          sub={d.top_products[0] ? fmtValue(d.top_products[0].revenue, "currency", cur) : "No sales yet"} />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <VisualView v={{ type: "line", title: "Daily sales trend", period: "Last 30 days", currency: cur, x_key: "period",
          data: d.daily_trend.map((r) => ({ ...r, period: String(r.period).slice(5) })), series: [{ key: "revenue", label: "Revenue" }], format: "currency" }} />
        <VisualView v={{ type: "bar", title: "Monthly sales trend", period: "Last 12 months", currency: cur, x_key: "period",
          data: d.monthly_trend, series: [{ key: "revenue", label: "Revenue" }], format: "currency" }} />
        <VisualView v={{ type: "bar", title: "Salesperson comparison", period: d.period.label, currency: cur, x_key: "name",
          data: d.top_salespeople, series: [{ key: "revenue", label: "Revenue" }], format: "currency" }} />
        <VisualView v={{ type: "pie", title: "Product category distribution", period: d.period.label, currency: cur,
          data: d.category_mix, name_key: "name", value_key: "revenue", format: "currency" }} />
        <VisualView v={{ type: "bar", title: "Top-selling products", period: d.period.label, currency: cur, x_key: "name",
          data: d.top_products, series: [{ key: "revenue", label: "Revenue" }], format: "currency" }} />
        {d.team_performance.length > 0 && (
          <div className="card p-4">
            <div className="mb-3 text-sm font-semibold">Team performance vs target</div>
            <VisualView bare v={{ type: "bar", title: "", currency: cur, x_key: "name", data: d.team_performance,
              series: [{ key: "target", label: "Target" }, { key: "actual", label: "Actual" }], format: "currency" }} />
            <div className="mt-3 flex flex-wrap gap-2">
              {d.team_performance.map((t) => (
                <span key={t.name} className="inline-flex items-center gap-1.5 text-xs text-slate-600">
                  {t.name}: {t.achievement_pct?.toFixed(1)}% <StatusPill s={t.status} />
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
      <MetaLine meta={d.meta} />
    </div>
  );
}
