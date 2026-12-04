import { useEffect, useState } from "react";
import { Download, Play } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import VisualView from "../components/Visual";
import { ErrorBox, MetaLine, PageHeader, PeriodPicker, Spinner, periodParams, useOptions, type PeriodValue } from "../components/ui";
import type { Meta, Visual } from "../types";

const TYPES: { value: string; label: string; group: string; roles?: string[] }[] = [
  { value: "summary", label: "Sales summary", group: "Overview" },
  { value: "daily", label: "Daily sales report", group: "Time" },
  { value: "weekly", label: "Weekly sales report", group: "Time" },
  { value: "monthly", label: "Monthly sales report", group: "Time" },
  { value: "yearly", label: "Yearly sales report", group: "Time" },
  { value: "salesperson", label: "Salesperson performance", group: "Breakdown" },
  { value: "product", label: "Product-wise sales", group: "Breakdown" },
  { value: "category", label: "Category-wise sales", group: "Breakdown" },
  { value: "team", label: "Team-wise sales", group: "Breakdown" },
  { value: "customer", label: "Customer-wise sales", group: "Breakdown" },
  { value: "target_salesperson", label: "Target vs achievement — salespeople", group: "Targets" },
  { value: "target_team", label: "Target vs achievement — teams", group: "Targets", roles: ["admin", "manager"] },
  { value: "target_company", label: "Target vs achievement — company", group: "Targets", roles: ["admin"] },
];

const DEFAULT_PERIOD: Record<string, string> = { daily: "last_30_days", weekly: "last_90_days", monthly: "last_12_months", yearly: "all_time" };

export default function ReportsPage() {
  const { user } = useAuth();
  const opts = useOptions();
  const [type, setType] = useState("summary");
  const [period, setPeriod] = useState<PeriodValue>({ period: "this_month" });
  const [team, setTeam] = useState("");
  const [sp, setSp] = useState("");
  const [category, setCategory] = useState("");
  const [result, setResult] = useState<{ result: { meta: Meta }; visuals: Visual[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const params = { type, ...periodParams(period), team: team || undefined, salesperson: sp || undefined, category: category || undefined };

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setResult(await api.get("/reports", params));
    } catch (e) {
      setError(e);
      setResult(null);
    } finally {
      setBusy(false);
    }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { run(); }, []);

  function changeType(t: string) {
    setType(t);
    if (DEFAULT_PERIOD[t]) setPeriod({ period: DEFAULT_PERIOD[t] });
  }

  const types = TYPES.filter((t) => !t.roles || t.roles.includes(user!.role));
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Sales Reports" subtitle="Generate, view and export reports. Results respect your access level." />
      <div className="card mb-4 grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-6 lg:items-end">
        <div className="lg:col-span-2">
          <label className="label">Report</label>
          <select className="input" value={type} onChange={(e) => changeType(e.target.value)}>
            {["Overview", "Time", "Breakdown", "Targets"].map((g) => (
              <optgroup key={g} label={g}>{types.filter((t) => t.group === g).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</optgroup>
            ))}
          </select>
        </div>
        <div className="lg:col-span-2">
          <label className="label">Period</label>
          <PeriodPicker value={period} onChange={setPeriod} />
        </div>
        {user?.role === "admin" && (
          <div>
            <label className="label">Team</label>
            <select className="input" value={team} onChange={(e) => setTeam(e.target.value)}>
              <option value="">All teams</option>
              {opts?.teams.map((t) => <option key={t.name}>{t.name}</option>)}
            </select>
          </div>
        )}
        {user?.role !== "salesperson" && (
          <div>
            <label className="label">Salesperson</label>
            <select className="input" value={sp} onChange={(e) => setSp(e.target.value)}>
              <option value="">All</option>
              {opts?.salespeople.filter((s) => !team || s.team === team).map((s) => <option key={s.name}>{s.name}</option>)}
            </select>
          </div>
        )}
        <div>
          <label className="label">Category</label>
          <select className="input" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {opts?.product_categories.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        <div className="flex gap-2 lg:col-span-1">
          <button className="btn-primary flex-1" onClick={run} disabled={busy}><Play size={15} /> Run</button>
          <button className="btn-secondary" title="Export CSV" aria-label="Export CSV" disabled={!result}
            onClick={() => api.download("/reports/export", params, "report.csv").catch(setError)}><Download size={15} /></button>
        </div>
      </div>
      <ErrorBox error={error} />
      {busy && <Spinner label="Running report…" />}
      {!busy && result && (
        <div className="space-y-4">
          <MetaLine meta={result.result.meta} />
          <div className="grid gap-4 lg:grid-cols-2">
            {result.visuals.map((v, i) => (
              <div key={i} className={v.type === "table" || v.type === "kpi" || result.visuals.length === 1 ? "lg:col-span-2" : ""}>
                <VisualView v={v} />
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
