import { useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { useAuth } from "../auth";
import { ErrorBox, PageHeader } from "../components/ui";

interface S { company_name: string; currency: string; fiscal_year_start_month: string; ai_engine: string; claude_model: string; sales_rows: number }

export default function SettingsPage() {
  const { user } = useAuth();
  const [s, setS] = useState<S | null>(null);
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { api.get<S>("/settings").then(setS).catch(setError); }, []);

  async function saveCompany(e: FormEvent) {
    e.preventDefault(); setError(null); setMsg(null);
    try { await api.put("/settings", { company_name: s!.company_name, currency: s!.currency }); setMsg("Settings saved."); }
    catch (err) { setError(err); }
  }
  async function changePw(e: FormEvent) {
    e.preventDefault(); setError(null); setMsg(null);
    if (pw.new_password !== pw.confirm) { setError(new Error("New passwords do not match.")); return; }
    try { await api.post("/auth/change-password", { current_password: pw.current_password, new_password: pw.new_password });
      setPw({ current_password: "", new_password: "", confirm: "" }); setMsg("Password changed."); }
    catch (err) { setError(err); }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader title="Settings" />
      <ErrorBox error={error} />
      {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</div>}
      <div className="card p-5">
        <div className="mb-3 font-semibold">My account</div>
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div><dt className="text-xs text-slate-500">Name</dt><dd>{user?.full_name}</dd></div>
          <div><dt className="text-xs text-slate-500">Email</dt><dd>{user?.email}</dd></div>
          <div><dt className="text-xs text-slate-500">Role</dt><dd className="capitalize">{user?.role}</dd></div>
          <div><dt className="text-xs text-slate-500">Data access</dt><dd>{user?.access_scope}</dd></div>
        </dl>
      </div>
      <form onSubmit={changePw} className="card space-y-3 p-5">
        <div className="font-semibold">Change password</div>
        <div className="grid gap-3 sm:grid-cols-3">
          <input className="input" type="password" placeholder="Current password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />
          <input className="input" type="password" placeholder="New password" required value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} />
          <input className="input" type="password" placeholder="Confirm new password" required value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} />
        </div>
        <button className="btn-primary">Update password</button>
      </form>
      {s && user?.role === "admin" && (
        <form onSubmit={saveCompany} className="card space-y-3 p-5">
          <div className="font-semibold">Company</div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div><label className="label">Company name</label><input className="input" value={s.company_name} onChange={(e) => setS({ ...s, company_name: e.target.value })} /></div>
            <div><label className="label">Currency code</label><input className="input" maxLength={8} value={s.currency} onChange={(e) => setS({ ...s, currency: e.target.value.toUpperCase() })} /></div>
          </div>
          <button className="btn-primary">Save</button>
        </form>
      )}
      {s && (
        <div className="card p-5 text-sm">
          <div className="mb-2 font-semibold">AI engine</div>
          {s.ai_engine === "claude"
            ? <p>Questions are answered by <b>Claude</b> ({s.claude_model}) using secure, role-scoped database tools.</p>
            : <p>Claude is not configured, so the <b>built-in query engine</b> answers common questions. An administrator can set <code>ANTHROPIC_API_KEY</code> on the server to enable Claude.</p>}
          <p className="mt-2 text-slate-500">Database: {s.sales_rows.toLocaleString()} sales records.</p>
        </div>
      )}
    </div>
  );
}
