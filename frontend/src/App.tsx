import type { ReactNode } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import { Spinner } from "./components/ui";
import ChatPage from "./pages/Chat";
import DashboardPage from "./pages/Dashboard";
import DataPage from "./pages/DataUpload";
import LoginPage from "./pages/Login";
import ReportsPage from "./pages/Reports";
import SettingsPage from "./pages/Settings";
import TeamPage from "./pages/Team";
import UsersPage from "./pages/Users";
import type { Role } from "./types";

function Guard({ children, roles }: { children: ReactNode; roles?: Role[] }) {
  const { user, loading } = useAuth();
  if (loading) return <Spinner />;
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Guard><Layout /></Guard>}>
        <Route index element={<DashboardPage />} />
        <Route path="chat" element={<ChatPage />} />
        <Route path="chat/:id" element={<ChatPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="team" element={<TeamPage />} />
        <Route path="data" element={<Guard roles={["admin"]}><DataPage /></Guard>} />
        <Route path="users" element={<Guard roles={["admin"]}><UsersPage /></Guard>} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
