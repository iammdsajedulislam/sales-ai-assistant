import { useEffect, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../api";
import { ErrorBox, Modal, PageHeader } from "../components/ui";
import { fmtValue } from "../format";
import type { Role, User } from "../types";

interface Team { id: number; name: string; region: string | null; members: number }
interface SP { id: number; name: string; email: string | null; team_id: number | null; team: string | null; is_active: boolean }
interface TargetRow { id: number; month: string; amount: number; salesperson: string | null; team: string | null; level: string }

const TABS = ["Users", "Salespeople", "Teams", "Targets"] as const;

function UsersTab({ teams, sps }: { teams: Team[]; sps: SP[] }) {
  const [users, setUsers] = useState<User[]>([]);
  const [edit, setEdit] = useState<Partial<User> & { password?: string } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = () => api.get<User[]>("/users").then(setUsers).catch(setError);
  useEffect(() => { load(); }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const body = { email: edit!.email, full_name: edit!.full_name, role: edit!.role, password: edit!.password || null,
      team_id: edit!.team_id || null, salesperson_id: edit!.salesperson_id || null, is_active: edit!.is_active ?? true };
    try {
      if (edit!.id) await api.put(`/users/${edit!.id}`, body); else await api.post("/users", body);
      setEdit(null); load();
    } catch (err) { setError(err); }
  }

  return (
    <>
      <div className="mb-3 flex justify-end">
        <button className="btn-primary" onClick={() => setEdit({ role: "salesperson", is_active: true })}><Plus size={15} /> Add user</button>
      </div>
      {!edit && <ErrorBox error={error} />}
      <div className="card overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500"><tr>
            {["Name", "Email", "Role", "Access", "Status", ""].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-slate-100">
            {users.map((u) => (
              <tr key={u.id}>
                <td className="px-4 py-2 font-medium">{u.full_name}</td>
                <td className="px-4 py-2">{u.email}</td>
                <td className="px-4 py-2 capitalize">{u.role}</td>
                <td className="px-4 py-2 text-xs text-slate-500">{u.access_scope}</td>
                <td className="px-4 py-2">{u.is_active ? <span className="chip bg-emerald-50 text-emerald-800">Active</span> : <span className="chip">Disabled</span>}</td>
                <td className="px-4 py-2 text-right">
                  <button className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Edit" onClick={() => setEdit({ ...u })}><Pencil size={15} /></button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {edit && (
        <Modal title={edit.id ? "Edit user" : "Add user"} onClose={() => setEdit(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox error={error} />
            <div><label className="label">Full name</label><input className="input" required value={edit.full_name ?? ""} onChange={(e) => setEdit({ ...edit, full_name: e.target.value })} /></div>
            <div><label className="label">Email</label><input className="input" type="email" required value={edit.email ?? ""} onChange={(e) => setEdit({ ...edit, email: e.target.value })} /></div>
            <div><label className="label">Role</label>
              <select className="input" value={edit.role} onChange={(e) => setEdit({ ...edit, role: e.target.value as Role })}>
                <option value="admin">Admin — full access</option><option value="manager">Manager — one team</option><option value="salesperson">Salesperson — own sales</option>
              </select></div>
            {edit.role === "manager" && (
              <div><label className="label">Team</label>
                <select className="input" required value={edit.team_id ?? ""} onChange={(e) => setEdit({ ...edit, team_id: Number(e.target.value) })}>
                  <option value="">Select team</option>{teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select></div>
            )}
            {edit.role === "salesperson" && (
              <div><label className="label">Salesperson profile (links the login to sales records)</label>
                <select className="input" required value={edit.salesperson_id ?? ""} onChange={(e) => setEdit({ ...edit, salesperson_id: Number(e.target.value) })}>
                  <option value="">Select salesperson</option>{sps.map((s) => <option key={s.id} value={s.id}>{s.name}{s.team ? ` (${s.team})` : ""}</option>)}
                </select></div>
            )}
            <div><label className="label">{edit.id ? "New password (leave blank to keep)" : "Password (min 8 chars, letters + numbers)"}</label>
              <input className="input" type="password" required={!edit.id} value={edit.password ?? ""} onChange={(e) => setEdit({ ...edit, password: e.target.value })} /></div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={edit.is_active ?? true} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
            <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => setEdit(null)}>Cancel</button><button className="btn-primary">Save</button></div>
          </form>
        </Modal>
      )}
    </>
  );
}

function SalespeopleTab({ teams, sps, reload }: { teams: Team[]; sps: SP[]; reload: () => void }) {
  const [edit, setEdit] = useState<Partial<SP> | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault();
    const body = { name: edit!.name, email: edit!.email || null, team_id: edit!.team_id || null, is_active: edit!.is_active ?? true };
    try { if (edit!.id) await api.put(`/salespeople/${edit!.id}`, body); else await api.post("/salespeople", body); setEdit(null); reload(); }
    catch (err) { setError(err); }
  }
  return (
    <>
      <div className="mb-3 flex justify-end"><button className="btn-primary" onClick={() => { setError(null); setEdit({ is_active: true }); }}><Plus size={15} /> Add salesperson</button></div>
      <div className="card overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500"><tr>{["Name", "Email", "Team", "Status", ""].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {sps.map((s) => (
              <tr key={s.id}>
                <td className="px-4 py-2 font-medium">{s.name}</td><td className="px-4 py-2">{s.email ?? "—"}</td><td className="px-4 py-2">{s.team ?? "—"}</td>
                <td className="px-4 py-2">{s.is_active ? "Active" : "Inactive"}</td>
                <td className="px-4 py-2 text-right"><button className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Edit" onClick={() => { setError(null); setEdit({ ...s }); }}><Pencil size={15} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {edit && (
        <Modal title={edit.id ? "Edit salesperson" : "Add salesperson"} onClose={() => setEdit(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox error={error} />
            <div><label className="label">Name (must match the name used in sales files)</label><input className="input" required value={edit.name ?? ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></div>
            <div><label className="label">Email</label><input className="input" type="email" value={edit.email ?? ""} onChange={(e) => setEdit({ ...edit, email: e.target.value })} /></div>
            <div><label className="label">Team</label>
              <select className="input" value={edit.team_id ?? ""} onChange={(e) => setEdit({ ...edit, team_id: Number(e.target.value) || null })}>
                <option value="">No team</option>{teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select></div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={edit.is_active ?? true} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /> Active</label>
            <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => setEdit(null)}>Cancel</button><button className="btn-primary">Save</button></div>
          </form>
        </Modal>
      )}
    </>
  );
}

function TeamsTab({ teams, reload }: { teams: Team[]; reload: () => void }) {
  const [edit, setEdit] = useState<Partial<Team> | null>(null);
  const [error, setError] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault();
    try { if (edit!.id) await api.put(`/teams/${edit!.id}`, { name: edit!.name, region: edit!.region }); else await api.post("/teams", { name: edit!.name, region: edit!.region }); setEdit(null); reload(); }
    catch (err) { setError(err); }
  }
  return (
    <>
      <div className="mb-3 flex justify-end"><button className="btn-primary" onClick={() => { setError(null); setEdit({}); }}><Plus size={15} /> Add team</button></div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {teams.map((t) => (
          <div key={t.id} className="card flex items-start justify-between p-4">
            <div><div className="font-semibold">{t.name}</div><div className="text-xs text-slate-500">{t.region ?? "—"} · {t.members} active members</div></div>
            <button className="rounded p-1 text-slate-500 hover:bg-slate-100" aria-label="Edit" onClick={() => { setError(null); setEdit({ ...t }); }}><Pencil size={15} /></button>
          </div>
        ))}
      </div>
      {edit && (
        <Modal title={edit.id ? "Edit team" : "Add team"} onClose={() => setEdit(null)}>
          <form onSubmit={save} className="space-y-3">
            <ErrorBox error={error} />
            <div><label className="label">Team name</label><input className="input" required value={edit.name ?? ""} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></div>
            <div><label className="label">Region</label><input className="input" value={edit.region ?? ""} onChange={(e) => setEdit({ ...edit, region: e.target.value })} /></div>
            <div className="flex justify-end gap-2"><button type="button" className="btn-secondary" onClick={() => setEdit(null)}>Cancel</button><button className="btn-primary">Save</button></div>
          </form>
        </Modal>
      )}
    </>
  );
}

function TargetsTab({ teams, sps }: { teams: Team[]; sps: SP[] }) {
  const now = new Date();
  const [month, setMonth] = useState(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  const [rows, setRows] = useState<TargetRow[]>([]);
  const [form, setForm] = useState({ level: "salesperson", id: "", amount: "" });
  const [error, setError] = useState<unknown>(null);
  const load = () => api.get<TargetRow[]>("/targets", { month }).then(setRows).catch(setError);
  useEffect(() => { load(); }, [month]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save(e: FormEvent) {
    e.preventDefault(); setError(null);
    try {
      await api.put("/targets", { month, amount: Number(form.amount),
        [form.level === "salesperson" ? "salesperson_id" : "team_id"]: Number(form.id) });
      setForm({ ...form, amount: "" }); load();
    } catch (err) { setError(err); }
  }
  async function remove(id: number) { await api.del(`/targets/${id}`); load(); }

  return (
    <div className="space-y-4">
      <form onSubmit={save} className="card grid gap-3 p-4 sm:grid-cols-5 sm:items-end">
        <div><label className="label">Month</label><input className="input" type="month" required value={month} onChange={(e) => setMonth(e.target.value)} /></div>
        <div><label className="label">Level</label>
          <select className="input" value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value, id: "" })}>
            <option value="salesperson">Salesperson</option><option value="team">Team</option>
          </select></div>
        <div><label className="label">{form.level === "team" ? "Team" : "Salesperson"}</label>
          <select className="input" required value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })}>
            <option value="">Select…</option>
            {(form.level === "team" ? teams : sps).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select></div>
        <div><label className="label">Target amount</label><input className="input" type="number" min={0} step="any" required value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></div>
        <button className="btn-primary">Set target</button>
      </form>
      <ErrorBox error={error} />
      <div className="text-xs text-slate-500">If a team has no team-level target, its target is the sum of its members' targets. Bulk targets can be uploaded on the Data Upload page.</div>
      <div className="card overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs uppercase text-slate-500"><tr>{["Month", "Level", "Salesperson", "Team", "Target", ""].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-100">
            {rows.length === 0 && <tr><td colSpan={6} className="px-4 py-4 text-slate-400">No targets for this month</td></tr>}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="px-4 py-2">{r.month}</td><td className="px-4 py-2 capitalize">{r.level}</td>
                <td className="px-4 py-2">{r.salesperson ?? "—"}</td><td className="px-4 py-2">{r.team ?? "—"}</td>
                <td className="px-4 py-2 tabular-nums">{fmtValue(r.amount, "currency")}</td>
                <td className="px-4 py-2 text-right"><button className="rounded p-1 text-slate-400 hover:text-red-600" aria-label="Delete target" onClick={() => remove(r.id)}><Trash2 size={15} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function UsersPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Users");
  const [teams, setTeams] = useState<Team[]>([]);
  const [sps, setSps] = useState<SP[]>([]);
  const reload = () => { api.get<Team[]>("/teams").then(setTeams); api.get<SP[]>("/salespeople").then(setSps); };
  useEffect(reload, []);
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Users, Team & Targets" subtitle="Manage logins and roles, the sales team, and monthly targets." />
      <div className="mb-4 flex gap-1 overflow-x-auto border-b border-slate-200">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${tab === t ? "border-brand-500 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800"}`}>{t}</button>
        ))}
      </div>
      {tab === "Users" && <UsersTab teams={teams} sps={sps} />}
      {tab === "Salespeople" && <SalespeopleTab teams={teams} sps={sps} reload={reload} />}
      {tab === "Teams" && <TeamsTab teams={teams} reload={reload} />}
      {tab === "Targets" && <TargetsTab teams={teams} sps={sps} />}
    </div>
  );
}
