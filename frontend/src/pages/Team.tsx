import { useEffect, useState } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import VisualView, { DataTable } from "../components/Visual";
import { ErrorBox, MetaLine, PageHeader, PeriodPicker, Spinner, periodParams, useOptions, type PeriodValue } from "../components/ui";
import type { Meta } from "../types";

interface TargetsRes { rows: Record<string, unknown>[]; totals: { target: number; actual: number; achievement_pct: number | null }; meta: Meta }
interface Perf { period: { label: string }; salespeople: TargetsRes; teams: TargetsRes | null; access_scope: string }

export default function TeamPage() {
  const { user } = useAuth();
  const opts = useOptions();
  const [period, setPeriod] = useState<PeriodValue>({ period: "this_month" });
  const [team, setTeam] = useState("");
  const [d, setD] = useState<Perf | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (period.period === "custom" && (!period.start_date || !period.end_date)) return;
    setD(null);
    setError(null);
    api.get<Perf>("/performance", { ...periodParams(period), team: team || undefined }).then(setD).catch(setError);
  }, [period, team]);

  const cur = d?.salespeople.meta.currency ?? "BDT";
  const spCols = [
    { key: "name", label: "Salesperson", format: "number" as const },
    { key: "team", label: "Team", format: "number" as const },
    { key: "actual", label: "Sales", format: "currency" as const },
    { key: "orders", label: "Orders", format: "number" as const },
    { key: "avg_order_value", label: "Avg order", format: "currency" as const },
    { key: "target", label: "Target", format: "currency" as const },
    { key: "achievement_pct", label: "Achievement %", format: "percent" as const },
    { key: "pace_pct", label: "Pace %", format: "percent" as const },
    { key: "status", label: "Status", format: "number" as const },
  ];

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title={user?.role === "salesperson" ? "My Performance" : "Team Performance"} subtitle={d?.access_scope}
        actions={<>
          {user?.role === "admin" && (
            <select className="input w-auto" value={team} onChange={(e) => setTeam(e.target.value)} aria-label="Team">
              <option value="">All teams</option>
              {opts?.teams.map((t) => <option key={t.name}>{t.name}</option>)}
            </select>
          )}
          <PeriodPicker value={period} onChange={setPeriod} />
        </>} />
      <ErrorBox error={error} />
      {!d && !error && <Spinner />}
      {d && (
        <div className="space-y-4">
          <VisualView v={{ type: "kpi", title: "Overview", period: d.period.label, currency: cur, items: [
            { label: "Sales", value: d.salespeople.totals.actual, format: "currency" },
            { label: "Target", value: d.salespeople.totals.target, format: "currency" },
            { label: "Achievement", value: d.salespeople.totals.achievement_pct ?? 0, format: "percent" },
            { label: "Salespeople", value: d.salespeople.rows.length, format: "number" },
          ] }} />
          <div className="grid gap-4 lg:grid-cols-2">
            {d.teams && d.teams.rows.length > 0 && (
              <VisualView v={{ type: "bar", title: "Team target vs achievement", period: d.period.label, currency: cur, x_key: "name",
                data: d.teams.rows, series: [{ key: "target", label: "Target" }, { key: "actual", label: "Actual" }], format: "currency" }} />
            )}
            <VisualView v={{ type: "bar", title: "Salesperson comparison", period: d.period.label, currency: cur, x_key: "name",
              data: [...d.salespeople.rows].sort((a, b) => Number(b.actual) - Number(a.actual)),
              series: [{ key: "target", label: "Target" }, { key: "actual", label: "Actual" }], format: "currency" }} />
          </div>
          <div className="card p-4">
            <div className="mb-3 text-sm font-semibold">Salesperson details</div>
            <DataTable v={{ type: "table", title: "", currency: cur, columns: spCols, rows: d.salespeople.rows }} maxHeight={520} />
          </div>
          <MetaLine meta={d.salespeople.meta} />
        </div>
      )}
    </div>
  );
}
