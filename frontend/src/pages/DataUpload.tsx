import { useEffect, useState, type ChangeEvent } from "react";
import { CheckCircle2, Download, FileSpreadsheet, Trash2, Upload } from "lucide-react";
import { api } from "../api";
import { ErrorBox, PageHeader } from "../components/ui";
import { fmtValue } from "../format";

interface UploadResult {
  dry_run: boolean; rows_total: number; rows_imported: number; rows_skipped: number; rows_rejected: number;
  errors: { row: number; error: string }[]; column_mapping: Record<string, string>;
  created: Record<string, string[]>; notes: string[]; preview?: Record<string, string>[];
  insights?: { revenue?: number; orders?: number; order_lines?: number; date_range?: { from: string; to: string };
    top_salespeople?: { name: string; revenue: number }[]; top_products?: { name: string; revenue: number }[];
    data_quality?: { zero_amount_lines: number; unusually_large_lines: number }; message?: string };
}
interface UploadRow { id: number; filename: string; kind: string; status: string; rows_total: number; rows_imported: number;
  rows_skipped: number; rows_rejected: number; created_at: string }

function ResultPanel({ r }: { r: UploadResult }) {
  return (
    <div className="mt-4 space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[["Rows in file", r.rows_total], [r.dry_run ? "Valid (would import)" : "Imported", r.rows_imported],
          ["Already in database", r.rows_skipped], ["Rejected", r.rows_rejected]].map(([l, v]) => (
          <div key={l as string} className="rounded-lg bg-slate-50 p-3">
            <div className="text-xs text-slate-500">{l}</div>
            <div className={`text-lg font-semibold ${l === "Rejected" && Number(v) > 0 ? "text-red-700" : ""}`}>{Number(v).toLocaleString()}</div>
          </div>
        ))}
      </div>
      <div className="text-xs text-slate-600">
        <span className="font-medium">Column mapping:</span>{" "}
        {Object.entries(r.column_mapping).map(([k, v]) => <span key={k} className="chip mr-1 mt-1">{v} → {k.replace("_", " ")}</span>)}
      </div>
      {r.notes.map((n) => <div key={n} className="text-xs text-slate-600">• {n}</div>)}
      {Object.entries(r.created ?? {}).some(([, v]) => v.length) && (
        <div className="text-xs text-slate-600">New records created: {Object.entries(r.created).filter(([, v]) => v.length)
          .map(([k, v]) => `${v.length} ${k}`).join(", ")}</div>
      )}
      {r.errors.length > 0 && (
        <div className="max-h-56 overflow-auto rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800">
          <div className="mb-1 font-medium">Rejected rows (fix these in the file and upload again — valid rows are not duplicated):</div>
          {r.errors.map((e, i) => <div key={i}>Row {e.row}: {e.error}</div>)}
        </div>
      )}
      {r.insights && !r.insights.message && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
          <div className="mb-1 flex items-center gap-1 font-medium"><CheckCircle2 size={16} /> Automatic analysis of the new data</div>
          <div>Period {r.insights.date_range?.from} → {r.insights.date_range?.to}: {fmtValue(r.insights.revenue, "currency")} from {r.insights.orders} orders ({r.insights.order_lines} lines).</div>
          {r.insights.top_salespeople?.length ? <div>Top salespeople: {r.insights.top_salespeople.map((s) => `${s.name} (${fmtValue(s.revenue, "currency", "BDT", true)})`).join(", ")}</div> : null}
          {r.insights.top_products?.length ? <div>Top products: {r.insights.top_products.map((s) => s.name).join(", ")}</div> : null}
          {r.insights.data_quality && (r.insights.data_quality.zero_amount_lines + r.insights.data_quality.unusually_large_lines > 0) && (
            <div className="text-amber-800">Check: {r.insights.data_quality.zero_amount_lines} zero-amount lines, {r.insights.data_quality.unusually_large_lines} unusually large lines.</div>
          )}
        </div>
      )}
    </div>
  );
}

function UploadCard({ kind, title, help, onDone }: { kind: "sales" | "targets"; title: string; help: string; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [res, setRes] = useState<UploadResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function go(dry: boolean) {
    if (!file) return;
    setBusy(true); setError(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      setRes(await api.post<UploadResult>(`/data/upload/${kind}`, fd, { dry_run: dry }));
      if (!dry) onDone();
    } catch (e) { setError(e); setRes(null); } finally { setBusy(false); }
  }

  return (
    <div className="card p-5">
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="font-semibold">{title}</div>
          <div className="mt-1 text-sm text-slate-500">{help}</div>
        </div>
        <button className="btn-secondary shrink-0 text-xs" onClick={() => api.download(`/data/template/${kind}`, {}, `${kind}_template.csv`)}>
          <Download size={14} /> Template
        </button>
      </div>
      <label className="mt-4 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 p-6 text-sm text-slate-500 hover:border-brand-500 hover:bg-brand-50">
        <FileSpreadsheet className="text-brand-500" />
        {file ? <span className="font-medium text-slate-800">{file.name} ({(file.size / 1024).toFixed(0)} KB)</span> : "Choose an Excel (.xlsx, .xls) or CSV file"}
        <input type="file" className="hidden" accept=".xlsx,.xls,.xlsm,.csv" onChange={(e: ChangeEvent<HTMLInputElement>) => { setFile(e.target.files?.[0] ?? null); setRes(null); }} />
      </label>
      <div className="mt-3 flex gap-2">
        <button className="btn-secondary" disabled={!file || busy} onClick={() => go(true)}>Validate only</button>
        <button className="btn-primary" disabled={!file || busy} onClick={() => go(false)}><Upload size={15} /> {busy ? "Processing…" : "Import"}</button>
      </div>
      <div className="mt-3"><ErrorBox error={error} /></div>
      {res && <ResultPanel r={res} />}
    </div>
  );
}

export default function DataPage() {
  const [uploads, setUploads] = useState<UploadRow[]>([]);
  const [stats, setStats] = useState<{ sales_rows: number; from: string | null; to: string | null; sample_data_loaded: boolean } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = () => {
    api.get<UploadRow[]>("/data/uploads").then(setUploads).catch(setError);
    api.get<typeof stats>("/data/stats").then(setStats).catch(setError);
  };
  useEffect(load, []);

  async function clearAll() {
    if (!confirm("Delete ALL sales, targets, teams, salespeople and non-admin users? This cannot be undone.")) return;
    try { await api.post("/data/clear"); load(); } catch (e) { setError(e); }
  }
  async function loadSample() {
    try { await api.post("/data/load-sample"); load(); } catch (e) { setError(e); }
  }

  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Data Management" subtitle={stats ? <>
        {stats.sales_rows.toLocaleString()} sales records{stats.from ? ` from ${stats.from} to ${stats.to}` : ""}
        {stats.sample_data_loaded && <span className="chip ml-2 bg-amber-50 text-amber-800">Sample data loaded</span>}</> : null}
        actions={<>
          {stats?.sales_rows === 0 && <button className="btn-secondary" onClick={loadSample}>Load sample data</button>}
          <button className="btn-danger" onClick={clearAll}><Trash2 size={15} /> Clear all data</button>
        </>} />
      <ErrorBox error={error} />
      <div className="grid gap-4 lg:grid-cols-2">
        <UploadCard kind="sales" title="Upload sales records" onDone={load}
          help="Required columns: Date, Order ID, Salesperson, Customer, Product and Amount (or Quantity + Unit Price). Optional: Team, SKU, Category, Discount, City, Segment. Column names are matched flexibly." />
        <UploadCard kind="targets" title="Upload sales targets" onDone={load}
          help="Columns: Month (YYYY-MM), Target, and Salesperson or Team. Existing targets for the same month are updated." />
      </div>
      <div className="card mt-4 p-4">
        <div className="mb-3 text-sm font-semibold">Upload history</div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="text-left text-xs uppercase text-slate-500"><tr>
              {["Date", "File", "Type", "Rows", "Imported", "Skipped", "Rejected", "Status"].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {uploads.length === 0 && <tr><td colSpan={8} className="px-3 py-4 text-slate-400">No uploads yet</td></tr>}
              {uploads.map((u) => (
                <tr key={u.id}>
                  <td className="px-3 py-2 whitespace-nowrap">{new Date(u.created_at).toLocaleString()}</td>
                  <td className="px-3 py-2">{u.filename}</td><td className="px-3 py-2">{u.kind}</td>
                  <td className="px-3 py-2">{u.rows_total}</td><td className="px-3 py-2">{u.rows_imported}</td>
                  <td className="px-3 py-2">{u.rows_skipped}</td><td className="px-3 py-2">{u.rows_rejected}</td>
                  <td className="px-3 py-2">{u.status.replace(/_/g, " ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <div className="mt-4 text-xs text-slate-500">
        Connecting a live database or CRM: the importer and analytics layer are separate modules, so a scheduled sync job can
        write into the same tables (see README, "Connecting a CRM or database").
      </div>
    </div>
  );
}
