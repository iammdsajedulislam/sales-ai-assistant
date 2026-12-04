import { useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import {
  BarChart3, Bot, Database, FileBarChart, LayoutDashboard, LogOut, Menu, Settings, Users, UsersRound, X,
} from "lucide-react";
import { useAuth } from "../auth";
import type { Role } from "../types";

const NAV: { to: string; label: string; icon: typeof Bot; roles?: Role[] }[] = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard },
  { to: "/chat", label: "AI Assistant", icon: Bot },
  { to: "/reports", label: "Sales Reports", icon: FileBarChart },
  { to: "/team", label: "Team Performance", icon: UsersRound },
  { to: "/data", label: "Data Upload", icon: Database, roles: ["admin"] },
  { to: "/users", label: "Users & Targets", icon: Users, roles: ["admin"] },
  { to: "/settings", label: "Settings", icon: Settings },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const items = NAV.filter((n) => !n.roles || (user && n.roles.includes(user.role)));

  const nav = (
    <nav className="flex flex-1 flex-col gap-1 px-3">
      {items.map(({ to, label, icon: Icon }) => (
        <NavLink key={to} to={to} end={to === "/"} onClick={() => setOpen(false)}
          className={({ isActive }) => `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition ${
            isActive ? "bg-brand-500/15 text-white" : "text-slate-300 hover:bg-white/5 hover:text-white"}`}>
          <Icon size={18} /> {label}
        </NavLink>
      ))}
    </nav>
  );

  const sidebar = (
    <div className="flex h-full flex-col bg-slate-900 py-5">
      <div className="mb-6 flex items-center gap-2 px-6">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-500"><BarChart3 size={18} className="text-white" /></div>
        <div>
          <div className="text-sm font-semibold text-white">Sales AI</div>
          <div className="text-[11px] text-slate-400">Analytics Assistant</div>
        </div>
      </div>
      {nav}
      <div className="mx-3 mt-4 rounded-lg bg-white/5 p-3">
        <div className="truncate text-sm font-medium text-white">{user?.full_name}</div>
        <div className="truncate text-xs capitalize text-slate-400">{user?.role}{user?.team ? ` · ${user.team}` : ""}</div>
        <button onClick={logout} className="mt-2 flex items-center gap-2 text-xs text-slate-300 hover:text-white">
          <LogOut size={14} /> Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen">
      <aside className="fixed inset-y-0 left-0 hidden w-60 lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/50" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64">{sidebar}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-60">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur lg:hidden">
          <button onClick={() => setOpen((x) => !x)} aria-label="Open menu" className="rounded p-1 hover:bg-slate-100">
            {open ? <X size={20} /> : <Menu size={20} />}
          </button>
          <span className="font-semibold">Sales AI</span>
        </header>
        <main className="flex-1 px-4 py-5 sm:px-6 lg:px-8"><Outlet /></main>
      </div>
    </div>
  );
}
