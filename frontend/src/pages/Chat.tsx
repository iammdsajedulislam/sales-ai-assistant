import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Bot, ChevronDown, History, Loader2, MessageSquarePlus, SendHorizonal, Trash2, User as UserIcon } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import VisualView from "../components/Visual";
import { ErrorBox } from "../components/ui";
import type { ChatMsg } from "../types";

const SUGGESTIONS: Record<string, string[]> = {
  admin: [
    "What is our total sales this month?", "Who is our top-performing salesperson this month?",
    "Which products have the highest sales?", "Compare this month's sales with last month",
    "What is the monthly sales growth?", "Which salesperson is below their sales target?",
    "Show me the sales performance of the Dhaka team", "What is our expected sales forecast?",
  ],
  manager: [
    "What is my team's total sales this month?", "How much sales did each salesperson generate this month?",
    "Who is below their sales target?", "Compare this month with last month",
    "Which customers purchased the most this quarter?", "Show weekly sales for the last 90 days",
  ],
  salesperson: [
    "What are my total sales this month?", "What is my target achievement?",
    "Show my daily sales for the last 30 days", "Which products have I sold the most this year?",
    "Compare my sales this month with last month", "Who are my top customers?",
  ],
};

interface Conv { id: number; title: string; updated_at: string }

function AssistantMessage({ m }: { m: ChatMsg }) {
  const [showHow, setShowHow] = useState(false);
  const ctx = m.payload.context;
  return (
    <div className="flex gap-3">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-500 text-white"><Bot size={16} /></div>
      <div className="min-w-0 flex-1 space-y-3">
        <div className="prose-chat text-[15px] leading-relaxed text-slate-800">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
        </div>
        {m.payload.visuals?.map((v, i) => <VisualView key={i} v={v} />)}
        {ctx && (ctx.periods?.length || ctx.filters?.length) ? (
          <div className="flex flex-wrap gap-1.5 text-xs">
            {ctx.periods?.map((p) => <span key={p} className="chip">📅 {p}</span>)}
            {ctx.filters?.map((f) => <span key={f} className="chip">🔎 {f}</span>)}
            {ctx.access_scope && <span className="chip">🔒 {ctx.access_scope}</span>}
          </div>
        ) : null}
        {(ctx?.notes?.length || m.payload.tool_calls?.length) ? (
          <div>
            <button className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800" onClick={() => setShowHow((x) => !x)}>
              <ChevronDown size={14} className={showHow ? "rotate-180" : ""} /> Calculation details
            </button>
            {showHow && (
              <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                {ctx?.notes?.map((n) => <div key={n}>• {n}</div>)}
                {m.payload.tool_calls?.filter((t) => t.tool !== "show_visual").map((t, i) => (
                  <div key={i} className="font-mono text-[11px] text-slate-500">query: {t.tool} {JSON.stringify(t.input)}</div>
                ))}
                <div className="text-slate-400">Answered by: {m.payload.engine === "claude" ? "Claude AI + sales database" : "built-in query engine + sales database"}</div>
              </div>
            )}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const { user } = useAuth();
  const [convs, setConvs] = useState<Conv[]>([]);
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [engine, setEngine] = useState<{ engine: string; description: string } | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const convId = id ? Number(id) : null;

  const loadConvs = () => api.get<Conv[]>("/chat/conversations").then(setConvs).catch(() => undefined);
  useEffect(() => { loadConvs(); api.get<typeof engine>("/chat/status").then(setEngine).catch(() => undefined); }, []);
  useEffect(() => {
    setError(null);
    if (!convId) { setMessages([]); return; }
    api.get<{ messages: ChatMsg[] }>(`/chat/conversations/${convId}`).then((c) => setMessages(c.messages)).catch(setError);
  }, [convId]);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function send(q: string) {
    const question = q.trim();
    if (!question || busy) return;
    setInput("");
    setError(null);
    setBusy(true);
    const temp: ChatMsg = { id: -Date.now(), role: "user", content: question, payload: {}, created_at: "" };
    setMessages((m) => [...m, temp]);
    try {
      const r = await api.post<{ conversation_id: number; message: ChatMsg }>("/chat/ask", { question, conversation_id: convId });
      setMessages((m) => [...m, r.message]);
      if (!convId) nav(`/chat/${r.conversation_id}`, { replace: true });
      loadConvs();
    } catch (e) {
      setError(e);
      setMessages((m) => m.filter((x) => x.id !== temp.id));
      setInput(question);
    } finally {
      setBusy(false);
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); }
  }

  async function remove(cid: number) {
    await api.del(`/chat/conversations/${cid}`);
    if (cid === convId) nav("/chat");
    loadConvs();
  }

  const history = (
    <div className="flex h-full flex-col">
      <button className="btn-primary m-3" onClick={() => { nav("/chat"); setShowHistory(false); }}><MessageSquarePlus size={16} /> New chat</button>
      <div className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
        {convs.length === 0 && <div className="px-3 py-2 text-xs text-slate-400">No conversations yet</div>}
        {convs.map((c) => (
          <div key={c.id} className={`group flex items-center rounded-lg ${c.id === convId ? "bg-slate-100" : "hover:bg-slate-50"}`}>
            <button className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm text-slate-700" title={c.title}
              onClick={() => { nav(`/chat/${c.id}`); setShowHistory(false); }}>{c.title}</button>
            <button className="mr-1 hidden rounded p-1 text-slate-400 hover:text-red-600 group-hover:block" aria-label="Delete conversation" onClick={() => remove(c.id)}>
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );

  return (
    <div className="-mx-4 -my-5 flex h-[calc(100vh-57px)] sm:-mx-6 lg:-mx-8 lg:h-screen">
      <aside className="hidden w-64 shrink-0 border-r border-slate-200 bg-white md:block">{history}</aside>
      {showHistory && (
        <div className="fixed inset-0 z-40 md:hidden" onClick={() => setShowHistory(false)}>
          <div className="absolute inset-0 bg-slate-900/40" />
          <aside className="absolute inset-y-0 left-0 w-72 bg-white" onClick={(e) => e.stopPropagation()}>{history}</aside>
        </div>
      )}
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5">
          <div className="flex items-center gap-2">
            <button className="rounded p-1 hover:bg-slate-100 md:hidden" onClick={() => setShowHistory(true)} aria-label="Chat history"><History size={18} /></button>
            <span className="font-semibold">AI Sales Assistant</span>
          </div>
          {engine && (
            <span className={`chip ${engine.engine === "claude" ? "bg-brand-50 text-brand-700" : "bg-amber-50 text-amber-800"}`} title={engine.description}>
              {engine.engine === "claude" ? "Claude AI" : "Built-in engine"}
            </span>
          )}
        </div>
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-4xl space-y-6 px-4 py-6">
            {messages.length === 0 && !busy && (
              <div className="py-8 text-center">
                <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-500 text-white"><Bot /></div>
                <h2 className="text-xl font-semibold">How can I help with your sales today?</h2>
                <p className="mt-1 text-sm text-slate-500">Answers come from the sales database. {user?.access_scope}</p>
                <div className="mx-auto mt-6 grid max-w-2xl gap-2 sm:grid-cols-2">
                  {(SUGGESTIONS[user?.role ?? "admin"]).map((s) => (
                    <button key={s} onClick={() => send(s)} className="card px-4 py-3 text-left text-sm text-slate-700 hover:border-brand-500 hover:bg-brand-50">{s}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) => m.role === "user" ? (
              <div key={m.id} className="flex justify-end gap-3">
                <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-brand-500 px-4 py-2.5 text-[15px] text-white">{m.content}</div>
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-600"><UserIcon size={16} /></div>
              </div>
            ) : <AssistantMessage key={m.id} m={m} />)}
            {busy && (
              <div className="flex items-center gap-3 text-sm text-slate-500">
                <div className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-500 text-white"><Bot size={16} /></div>
                <Loader2 size={16} className="animate-spin" /> Querying the sales database…
              </div>
            )}
            <ErrorBox error={error} />
            <div ref={endRef} />
          </div>
        </div>
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); send(input); }} className="border-t border-slate-200 bg-white p-3">
          <div className="mx-auto flex max-w-4xl items-end gap-2 rounded-2xl border border-slate-300 bg-white p-2 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-100">
            <textarea rows={1} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKey} maxLength={2000}
              placeholder="Ask about sales, targets, products, customers…" aria-label="Your question"
              className="max-h-40 flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] outline-none" />
            <button className="btn-primary rounded-xl px-3" disabled={busy || !input.trim()} aria-label="Send"><SendHorizonal size={16} /></button>
          </div>
          <div className="mx-auto mt-1.5 max-w-4xl text-center text-[11px] text-slate-400">
            Figures are calculated from the database for your access level. Forecasts are estimates.
          </div>
        </form>
      </section>
    </div>
  );
}
