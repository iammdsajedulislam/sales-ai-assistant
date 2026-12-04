import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { api } from "../api";
import { PERIODS } from "../format";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-xl font-semibold text-slate-900 sm:text-2xl">{title}</h1>
        {subtitle && <div className="mt-1 text-sm text-slate-500">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Spinner({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-slate-500 justify-center">
      <Loader2 className="animate-spin" size={16} /> {label}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
      <AlertTriangle size={16} className="mt-0.5 shrink-0" /> {error instanceof Error ? error.message : String(error)}
    </div>
  );
}

export interface PeriodValue { period: string; start_date?: string; end_date?: string }

export function periodParams(p: PeriodValue) {
  return p.period === "custom" ? { start_date: p.start_date, end_date: p.end_date } : { period: p.period };
}

export function PeriodPicker({ value, onChange }: { value: PeriodValue; onChange: (v: PeriodValue) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select className="input w-auto" value={value.period} aria-label="Period"
        onChange={(e) => onChange({ ...value, period: e.target.value })}>
        {PERIODS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
      </select>
      {value.period === "custom" && (
        <>
          <input type="date" className="input w-auto" value={value.start_date ?? ""} aria-label="Start date"
            onChange={(e) => onChange({ ...value, start_date: e.target.value })} />
          <span className="text-slate-400">–</span>
          <input type="date" className="input w-auto" value={value.end_date ?? ""} aria-label="End date"
            onChange={(e) => onChange({ ...value, end_date: e.target.value })} />
        </>
      )}
    </div>
  );
}

export function useOptions() {
  const [opts, setOpts] = useState<{
    teams: { name: string }[]; salespeople: { name: string; team: string | null }[];
    products: { name: string }[]; product_categories: string[]; data_available: { from: string | null; to: string | null };
    access_scope: string; currency: string;
  } | null>(null);
  useEffect(() => { api.get<typeof opts>("/options").then(setOpts).catch(() => undefined); }, []);
  return opts;
}

export function MetaLine({ meta }: { meta?: { period?: { label: string; start: string; end: string }; filters?: string[]; access_scope?: string; notes?: string[] } }) {
  if (!meta) return null;
  return (
    <div className="mt-3 space-y-1 text-xs text-slate-500">
      <div className="flex flex-wrap gap-1.5">
        {meta.period && <span className="chip">📅 {meta.period.label} ({meta.period.start} → {meta.period.end})</span>}
        {meta.filters?.map((f) => <span key={f} className="chip">🔎 {f}</span>)}
        {meta.access_scope && <span className="chip">🔒 {meta.access_scope}</span>}
      </div>
      {meta.notes?.map((n) => <div key={n}>• {n}</div>)}
    </div>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={onClose}>
      <div className="card w-full max-w-md p-5" onClick={(e) => e.stopPropagation()} role="dialog" aria-label={title}>
        <div className="mb-4 text-lg font-semibold">{title}</div>
        {children}
      </div>
    </div>
  );
}
