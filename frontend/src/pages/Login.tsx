import { useState, type FormEvent } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { BarChart3, Bot, LineChart, ShieldCheck } from "lucide-react";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/ui";

const DEMO = [
  { label: "Admin", email: "admin@company.com", password: "Admin@123" },
  { label: "Manager (Dhaka)", email: "manager.dhaka@company.com", password: "Demo@123" },
  { label: "Salesperson", email: "rahim.ahmed@company.com", password: "Demo@123" },
];

export default function LoginPage() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to="/" replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      nav("/");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <div className="hidden flex-col justify-between bg-slate-900 p-12 text-white lg:flex">
        <div className="flex items-center gap-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-500"><BarChart3 size={20} /></div>
          <span className="text-lg font-semibold">Sales AI Assistant</span>
        </div>
        <div className="space-y-6">
          <h2 className="text-3xl font-semibold leading-tight">Ask about your sales in plain English.<br />Get exact answers from your own data.</h2>
          <ul className="space-y-3 text-slate-300">
            <li className="flex gap-3"><Bot className="text-brand-100" size={20} /> Answers are calculated from the sales database, never guessed</li>
            <li className="flex gap-3"><LineChart className="text-brand-100" size={20} /> Tables, charts and KPI cards with every answer</li>
            <li className="flex gap-3"><ShieldCheck className="text-brand-100" size={20} /> Role-based access: everyone sees only the data they're allowed to</li>
          </ul>
        </div>
        <div className="text-xs text-slate-500">Internal use only</div>
      </div>
      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4">
          <div>
            <h1 className="text-2xl font-semibold">Sign in</h1>
            <p className="text-sm text-slate-500">Use your company account.</p>
          </div>
          <ErrorBox error={error} />
          <div>
            <label className="label" htmlFor="email">Email</label>
            <input id="email" className="input" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div>
            <label className="label" htmlFor="password">Password</label>
            <input id="password" className="input" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
          <button className="btn-primary w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
          <div className="rounded-lg border border-dashed border-slate-300 p-3">
            <div className="mb-2 text-xs font-medium text-slate-500">Demo accounts (sample data)</div>
            <div className="flex flex-wrap gap-2">
              {DEMO.map((d) => (
                <button type="button" key={d.email} className="btn-secondary px-2.5 py-1 text-xs"
                  onClick={() => { setEmail(d.email); setPassword(d.password); }}>{d.label}</button>
              ))}
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
