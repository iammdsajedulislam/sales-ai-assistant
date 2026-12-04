export type Role = "admin" | "manager" | "salesperson";

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: Role;
  team_id: number | null;
  team: string | null;
  salesperson_id: number | null;
  salesperson: string | null;
  is_active: boolean;
  last_login_at: string | null;
  access_scope: string;
}

export type Fmt = "currency" | "percent" | "number";

export interface Column { key: string; label: string; format: Fmt }
export interface Series { key: string; label: string; dashed?: boolean }

export interface Visual {
  type: "kpi" | "table" | "bar" | "line" | "pie";
  title: string;
  subtitle?: string;
  period?: string | null;
  currency: string;
  items?: { label: string; value: number; format: Fmt; previous?: number; delta_pct?: number | null }[];
  columns?: Column[];
  rows?: Record<string, unknown>[];
  data?: Record<string, unknown>[];
  x_key?: string;
  series?: Series[];
  format?: Fmt;
  name_key?: string;
  value_key?: string;
}

export interface AnswerContext {
  periods?: string[];
  filters?: string[];
  access_scope?: string;
  notes?: string[];
  currency?: string;
}

export interface ChatMsg {
  id: number;
  role: "user" | "assistant";
  content: string;
  payload: {
    visuals?: Visual[];
    context?: AnswerContext;
    tool_calls?: { tool: string; input: Record<string, unknown> }[];
    engine?: string;
  };
  created_at: string;
}

export interface Meta {
  currency: string;
  access_scope: string;
  filters: string[];
  notes: string[];
  period?: { label: string; start: string; end: string; days: number };
  data_available?: { from: string | null; to: string | null };
}
