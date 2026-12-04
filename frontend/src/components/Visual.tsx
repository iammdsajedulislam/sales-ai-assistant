import { useMemo, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip,
  XAxis, YAxis,
} from "recharts";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import type { Fmt, Visual } from "../types";
import { SERIES_COLORS, fmtValue } from "../format";

const AXIS = { fontSize: 11, fill: "#64748b" };
const GRID = "#eef2f7";

function TooltipBox({ active, payload, label, format, currency }: {
  active?: boolean; payload?: { name: string; value: number; color: string }[]; label?: string;
  format?: Fmt; currency: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      {label && <div className="mb-1 font-medium text-slate-800">{label}</div>}
      {payload.filter((p) => p.value !== null && p.value !== undefined).map((p) => (
        <div key={p.name} className="flex items-center gap-2 text-slate-700">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
          <span>{p.name}:</span>
          <span className="font-medium text-slate-900">{fmtValue(p.value, format, currency)}</span>
        </div>
      ))}
    </div>
  );
}

export function KpiCards({ v }: { v: Visual }) {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {(v.items ?? []).map((it) => (
        <div key={it.label} className="rounded-lg border border-slate-200 bg-slate-50/60 p-3">
          <div className="text-xs text-slate-500">{it.label}</div>
          <div className="mt-1 text-lg font-semibold text-slate-900">{fmtValue(it.value, it.format, v.currency)}</div>
          {it.delta_pct !== undefined && (
            <div className={`mt-0.5 flex items-center gap-1 text-xs ${
              it.delta_pct === null ? "text-slate-500" : it.delta_pct >= 0 ? "text-emerald-700" : "text-red-700"}`}>
              {it.delta_pct !== null && (it.delta_pct >= 0 ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
              {it.delta_pct === null ? "no previous value" : `${Math.abs(it.delta_pct).toFixed(2)}%`}
              {it.previous !== undefined && (
                <span className="text-slate-500">· was {fmtValue(it.previous, it.format, v.currency, true)}</span>
              )}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export function DataTable({ v, maxHeight = 360 }: { v: Visual; maxHeight?: number }) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const rows = useMemo(() => {
    const r = [...(v.rows ?? [])];
    if (sort) r.sort((a, b) => {
      const x = a[sort.key], y = b[sort.key];
      if (typeof x === "number" && typeof y === "number") return (x - y) * sort.dir;
      return String(x ?? "").localeCompare(String(y ?? "")) * sort.dir;
    });
    return r;
  }, [v.rows, sort]);
  if (!rows.length) return <div className="text-sm text-slate-500">No rows.</div>;
  return (
    <div className="overflow-auto rounded-lg border border-slate-200" style={{ maxHeight }}>
      <table className="min-w-full text-sm">
        <thead className="sticky top-0 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
          <tr>
            {v.columns!.map((c) => (
              <th key={c.key} className="cursor-pointer whitespace-nowrap px-3 py-2 font-medium hover:text-slate-800"
                onClick={() => setSort((s) => ({ key: c.key, dir: s?.key === c.key && s.dir === -1 ? 1 : -1 }))}>
                <span className="inline-flex items-center gap-1">{c.label}<ChevronsUpDown size={11} /></span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rows.map((r, i) => (
            <tr key={i} className="hover:bg-slate-50">
              {v.columns!.map((c) => (
                <td key={c.key} className={`whitespace-nowrap px-3 py-1.5 ${c.format !== "number" || typeof r[c.key] === "number" ? "tabular-nums" : ""} ${typeof r[c.key] === "number" ? "text-right" : ""}`}>
                  {c.key === "status" ? <StatusPill s={String(r[c.key])} /> : fmtValue(r[c.key], c.format, v.currency)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function StatusPill({ s }: { s: string }) {
  const map: Record<string, string> = {
    "target met": "bg-emerald-50 text-emerald-800 ring-emerald-200",
    "on pace": "bg-sky-50 text-sky-800 ring-sky-200",
    "behind pace": "bg-amber-50 text-amber-800 ring-amber-200",
    "below target": "bg-red-50 text-red-800 ring-red-200",
  };
  const icon: Record<string, string> = { "target met": "✓", "on pace": "→", "behind pace": "!", "below target": "↓" };
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs ring-1 ${map[s] ?? "bg-slate-50 text-slate-600 ring-slate-200"}`}>
      {icon[s] && <span aria-hidden>{icon[s]}</span>}{s}
    </span>
  );
}

function BarViz({ v, height }: { v: Visual; height?: number }) {
  const data = v.data ?? [];
  const series = v.series ?? [];
  const horizontal = v.x_key === "name";
  const h = height ?? (horizontal ? Math.max(180, Math.min(data.length, 25) * (series.length > 1 ? 34 : 28) + 40) : 280);
  const shown = horizontal ? data.slice(0, 25) : data;
  return (
    <ResponsiveContainer width="100%" height={h}>
      <BarChart data={shown} layout={horizontal ? "vertical" : "horizontal"} barGap={2}
        margin={{ top: 8, right: 16, bottom: 4, left: horizontal ? 8 : 0 }}>
        <CartesianGrid stroke={GRID} horizontal={!horizontal} vertical={horizontal} />
        {horizontal ? (
          <>
            <XAxis type="number" tick={AXIS} tickFormatter={(x) => fmtValue(x, v.format === "percent" ? "percent" : "number", v.currency, true)} axisLine={false} tickLine={false} />
            <YAxis type="category" dataKey={v.x_key} tick={AXIS} width={130} axisLine={false} tickLine={false} interval={0} />
          </>
        ) : (
          <>
            <XAxis dataKey={v.x_key} tick={AXIS} axisLine={false} tickLine={false} minTickGap={8} />
            <YAxis tick={AXIS} tickFormatter={(x) => fmtValue(x, v.format === "percent" ? "percent" : "number", v.currency, true)} axisLine={false} tickLine={false} width={56} />
          </>
        )}
        <Tooltip cursor={{ fill: "#f1f5f9" }} content={<TooltipBox format={v.format} currency={v.currency} />} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" iconSize={8} />}
        {series.map((s, i) => (
          <Bar key={s.key} dataKey={s.key} name={s.label} fill={SERIES_COLORS[i % SERIES_COLORS.length]}
            radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} maxBarSize={horizontal ? 18 : 42} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

function LineViz({ v, height = 280 }: { v: Visual; height?: number }) {
  const data = v.data ?? [];
  const series = v.series ?? [];
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={v.x_key} tick={AXIS} axisLine={false} tickLine={false} minTickGap={16} />
        <YAxis tick={AXIS} tickFormatter={(x) => fmtValue(x, "number", v.currency, true)} axisLine={false} tickLine={false} width={56} />
        <Tooltip content={<TooltipBox format={v.format} currency={v.currency} />} cursor={{ stroke: "#94a3b8", strokeDasharray: "3 3" }} />
        {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} iconType="plainline" />}
        {series.map((s, i) => (
          <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
            strokeWidth={2} strokeDasharray={s.dashed ? "6 4" : undefined} connectNulls={false}
            dot={data.length <= 16 ? { r: 4, strokeWidth: 2, fill: "#fff" } : false} activeDot={{ r: 5 }} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

function PieViz({ v }: { v: Visual }) {
  const nameKey = v.name_key ?? "name";
  const valueKey = v.value_key ?? "revenue";
  const data = useMemo(() => {
    const rows = [...(v.data ?? [])].sort((a, b) => Number(b[valueKey]) - Number(a[valueKey]));
    if (rows.length <= 6) return rows.map((r) => ({ name: String(r[nameKey]), value: Number(r[valueKey]) }));
    const top = rows.slice(0, 5).map((r) => ({ name: String(r[nameKey]), value: Number(r[valueKey]) }));
    const other = rows.slice(5).reduce((s, r) => s + Number(r[valueKey]), 0);
    return [...top, { name: "Other", value: other }];
  }, [v.data, nameKey, valueKey]);
  const total = data.reduce((s, d) => s + d.value, 0);
  return (
    <ResponsiveContainer width="100%" height={280}>
      <PieChart>
        <Pie data={data} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="85%" paddingAngle={1}
          stroke="#fff" strokeWidth={2}
          label={({ percent }) => (percent > 0.06 ? `${(percent * 100).toFixed(0)}%` : "")} labelLine={false}>
          {data.map((d, i) => <Cell key={d.name} fill={d.name === "Other" ? "#94a3b8" : SERIES_COLORS[i]} />)}
        </Pie>
        <Tooltip formatter={(val: number) => `${fmtValue(val, v.format, v.currency)} (${((val / total) * 100).toFixed(1)}%)`} />
        <Legend wrapperStyle={{ fontSize: 12 }} iconType="circle" iconSize={8} layout="vertical" align="right" verticalAlign="middle" />
      </PieChart>
    </ResponsiveContainer>
  );
}

export default function VisualView({ v, bare = false }: { v: Visual; bare?: boolean }) {
  const [asTable, setAsTable] = useState(false);
  const canToggle = (v.type === "bar" || v.type === "line" || v.type === "pie") && (v.data?.length ?? 0) > 0;
  const tableFromChart: Visual | null = canToggle ? {
    ...v, type: "table",
    rows: v.data,
    columns: [
      { key: v.x_key ?? v.name_key ?? "name", label: "", format: "number" },
      ...(v.series ?? [{ key: v.value_key ?? "revenue", label: "Value" }]).map((s) => ({ key: s.key, label: s.label, format: v.format ?? "number" })),
    ],
  } : null;
  const body = asTable && tableFromChart ? <DataTable v={tableFromChart} /> :
    v.type === "kpi" ? <KpiCards v={v} /> :
    v.type === "table" ? <DataTable v={v} /> :
    v.type === "line" ? <LineViz v={v} /> :
    v.type === "pie" ? <PieViz v={v} /> : <BarViz v={v} />;
  if (bare) return body;
  return (
    <div className="card p-4">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-slate-800">{v.title}</div>
          {(v.subtitle || v.period) && <div className="text-xs text-slate-500">{v.subtitle ?? v.period}</div>}
        </div>
        {canToggle && (
          <button className="text-xs text-brand-600 hover:underline" onClick={() => setAsTable((x) => !x)}>
            {asTable ? "Show chart" : "Show as table"}
          </button>
        )}
      </div>
      {body}
    </div>
  );
}
