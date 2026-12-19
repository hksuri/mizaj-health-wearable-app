"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { ChartPanel } from "@/components/ChartPanel";
import { LogoMark } from "@/components/LogoMark";
import { MarkdownMessage } from "@/lib/markdown";
import { Sidebar } from "@/components/Sidebar";
import { ThemeToggle } from "@/components/ThemeToggle";
import {
  fetchLatestMetrics,
  formatHomeDelta,
  formatHomeMetric,
  homeDeltaTone,
  sparklineEnd,
  sparklinePoints,
  sparklineRange,
  streamChat,
  type ChartSpec,
  type ChatMessage,
  type LatestMetric,
  type ToolChip,
  type TurnMeta,
} from "@/lib/chat";
import {
  getServerSessions,
  loadSessions,
  saveSessions,
  sessionTitle,
  subscribeSessions,
  upsertSession,
} from "@/lib/sessions";

const PROMPTS = [
  { tag: "trend", text: "Is my resting heart rate trending down since I started lifting?" },
  { tag: "compare", text: "Did my sleep change after I started training 4–5× a week?" },
  { tag: "seasonal", text: "Have my steps dropped since the snow started in Ithaca?" },
  { tag: "anomaly", text: "Any unusual resting HR days this month I should look at?" },
  { tag: "correlate", text: "Do nights with more deep sleep line up with a lower resting HR?" },
  { tag: "chart", text: "Plot my active minutes by week since September." },
];

let clientNow: number | null = null;
let clientDateLabel = "";

function subscribeClock() {
  return () => {};
}

function getClientNow() {
  if (clientNow == null) clientNow = Date.now();
  return clientNow;
}

function getServerNow() {
  return null;
}

function getClientDateLabel() {
  if (!clientDateLabel) {
    clientDateLabel = new Date(getClientNow()).toLocaleDateString("en-US", {
      weekday: "long",
      month: "long",
      day: "numeric",
    });
  }
  return clientDateLabel;
}

function getServerDateLabel() {
  return "";
}

function formatArgs(args: unknown): string {
  if (args == null) return "";
  if (typeof args === "string") return args;
  try {
    return JSON.stringify(args);
  } catch {
    return String(args);
  }
}

export function ChatApp() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const sessions = useSyncExternalStore(subscribeSessions, loadSessions, getServerSessions);
  const [query, setQuery] = useState("");
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [traceOn, setTraceOn] = useState(true);
  const [railOn, setRailOn] = useState(true);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const [pinned, setPinned] = useState<ChartSpec | null>(null);
  const [homeMetrics, setHomeMetrics] = useState<LatestMetric[] | null>(null);
  const nowMs = useSyncExternalStore(subscribeClock, getClientNow, getServerNow);
  const dateLabel = useSyncExternalStore(subscribeClock, getClientDateLabel, getServerDateLabel);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight });
  }, [messages, busy]);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 1023px)");
    const update = () => setNarrow(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchLatestMetrics()
      .then((metrics) => {
        if (!cancelled) setHomeMetrics(metrics);
      })
      .catch(() => {
        if (!cancelled) setHomeMetrics([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const persist = useCallback((id: string, nextMessages: ChatMessage[]) => {
    const stored = upsertSession(loadSessions(), {
      id,
      title: sessionTitle(nextMessages),
      updatedAt: new Date().toISOString(),
      messages: nextMessages,
    });
    saveSessions(stored);
  }, []);

  const startNewChat = useCallback(() => {
    setSessionId(null);
    setMessages([]);
    setInput("");
    setError(null);
    setPinned(null);
    setSidebarOpen(false);
  }, []);

  const openSession = useCallback((id: string) => {
    const found = loadSessions().find((s) => s.id === id);
    if (!found) return;
    setSessionId(found.id);
    setMessages(found.messages);
    setError(null);
    setPinned(found.messages.find((m) => m.chart)?.chart ?? null);
    setSidebarOpen(false);
  }, []);

  useEffect(() => {
    function onKey(e: globalThis.KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "n") {
        e.preventDefault();
        startNewChat();
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSidebarOpen(true);
        window.setTimeout(() => document.getElementById("chat-search")?.focus(), 0);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [startNewChat]);

  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setInput("");
    setError(null);
    setBusy(true);

    const userMsg: ChatMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: trimmed,
    };
    const assistantId = crypto.randomUUID();
    const optimistic = [
      ...messages,
      userMsg,
      { id: assistantId, role: "assistant" as const, content: "", tools: [] },
    ];
    setMessages(optimistic);

    let tools: ToolChip[] = [];
    let chart: ChartSpec | undefined;
    let meta: TurnMeta | undefined;
    let content = "";
    let nextSession = sessionId;

    const patchAssistant = (update: Partial<ChatMessage>) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? { ...m, ...update } : m)),
      );
    };

    try {
      nextSession = await streamChat(trimmed, sessionId, (event, data) => {
        if (event === "text_delta" && data && typeof data === "object" && "text" in data) {
          content += String((data as { text: string }).text);
          patchAssistant({ content });
        }
        if (event === "tool_call" && data && typeof data === "object") {
          const d = data as { id: string; name: string; args: unknown };
          tools = [...tools, { id: d.id, name: d.name, args: d.args }];
          patchAssistant({ tools: [...tools] });
        }
        if (event === "tool_result" && data && typeof data === "object") {
          const d = data as { id: string; ok: boolean; summary: string };
          tools = tools.map((t) =>
            t.id === d.id ? { ...t, ok: d.ok, summary: d.summary } : t,
          );
          patchAssistant({ tools: [...tools] });
        }
        if (event === "chart") {
          chart = data as ChartSpec;
          patchAssistant({ chart });
        }
        if (event === "done" && data && typeof data === "object") {
          meta = data as TurnMeta;
          patchAssistant({ meta });
        }
        if (event === "error" && data && typeof data === "object" && "message" in data) {
          setError(String((data as { message: string }).message));
        }
      });
      if (nextSession) setSessionId(nextSession);
      const finalMessages = optimistic.map((m) =>
        m.id === assistantId ? { ...m, content, tools, chart, meta } : m,
      );
      setMessages(finalMessages);
      if (nextSession) persist(nextSession, finalMessages);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat failed");
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void send(input);
  }

  function onComposerKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void send(input);
    }
  }

  const empty = messages.length === 0;
  const title = empty ? "New chat" : sessionTitle(messages);
  const lastMeta = [...messages].reverse().find((m) => m.meta)?.meta;
  const turnCount = messages.filter((m) => m.role === "user").length;
  return (
    <div className="girih-bg relative min-h-screen overflow-hidden text-[var(--m-text)]">
      <div
        aria-hidden
        className="pointer-events-none absolute -left-40 -top-52 h-[640px] w-[640px] rounded-full bg-[var(--m-blob-a)] blur-[100px]"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -bottom-56 -right-44 h-[620px] w-[620px] rounded-full bg-[var(--m-blob-b)] blur-[110px]"
      />

      <div className="relative flex min-h-screen flex-col gap-3 p-3 lg:flex-row">
        <button
          type="button"
          aria-label="Dismiss sidebar"
          className={`sidebar-backdrop fixed inset-0 z-10 bg-black/30 lg:hidden ${
            sidebarOpen ? "is-open" : ""
          }`}
          onClick={() => setSidebarOpen(false)}
          tabIndex={sidebarOpen ? 0 : -1}
        />
        <div
          className={`sidebar-shell lg:static lg:flex lg:w-[260px] lg:shrink-0 ${
            sidebarOpen ? "is-open" : ""
          }`}
          aria-hidden={narrow && !sidebarOpen}
        >
          <Sidebar
            sessions={sessions}
            activeId={sessionId}
            query={query}
            onQuery={setQuery}
            onNewChat={startNewChat}
            onSelect={openSession}
            onClose={() => setSidebarOpen(false)}
            nowMs={nowMs}
          />
        </div>

        <main className="flex min-h-[calc(100vh-24px)] min-w-0 flex-1 flex-col overflow-hidden rounded-[18px] border border-[var(--m-hair)] bg-[var(--m-glass)] shadow-[var(--m-shadow)] backdrop-blur-[24px]">
          <header className="flex flex-wrap items-center gap-3 border-b border-[var(--m-hair)] px-3.5 py-3 pl-4 sm:pl-[22px]">
            <button
              type="button"
              aria-label="Open sidebar"
              onClick={() => setSidebarOpen(true)}
              className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[var(--m-hair)] hover:bg-[var(--m-chip)] lg:hidden"
            >
              <svg
                aria-hidden
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
              >
                <path d="M4 7h16M4 12h16M4 17h16" />
              </svg>
            </button>
            <div className="min-w-0">
              <h1 className="truncate text-[15px] font-semibold tracking-[-0.01em]">{title}</h1>
              {!empty ? (
                <div className="text-xs text-[var(--m-faint)]">
                  {turnCount} turn{turnCount === 1 ? "" : "s"} · claude-haiku-5-5
                </div>
              ) : null}
            </div>
            <div className="ml-auto flex items-center gap-2">
              {!empty ? (
                <button
                  type="button"
                  aria-pressed={traceOn}
                  onClick={() => setTraceOn((v) => !v)}
                  className="flex h-9 items-center gap-1.5 rounded-[10px] border border-[var(--m-hair)] px-3 text-[13px] hover:bg-[var(--m-chip)]"
                  style={{ background: traceOn ? "var(--m-sel)" : "transparent" }}
                >
                  <svg
                    aria-hidden
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M4 17l6-5-6-5M12 19h8" />
                  </svg>
                  Trace
                </button>
              ) : null}
              <ThemeToggle />
              {!empty ? (
                <button
                  type="button"
                  aria-label="Toggle insights panel"
                  aria-pressed={railOn}
                  onClick={() => setRailOn((v) => !v)}
                  className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[var(--m-hair)] hover:bg-[var(--m-chip)]"
                  style={{ background: railOn ? "var(--m-sel)" : "transparent" }}
                >
                  <svg
                    aria-hidden
                    width="17"
                    height="17"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinejoin="round"
                  >
                    <rect x="3" y="4" width="18" height="16" rx="3" />
                    <path d="M15 4v16" />
                  </svg>
                </button>
              ) : null}
            </div>
          </header>

          {empty ? (
            <div className="flex flex-1 flex-col justify-center px-6 py-10">
              <div className="mx-auto flex w-full max-w-[780px] flex-col gap-7">
                <div className="flex flex-col items-center gap-3 text-center">
                  <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-[var(--m-hair)] bg-[var(--m-glass2)] text-[var(--m-accent)] shadow-[var(--m-shadow)]">
                    <LogoMark size={30} withDot />
                  </div>
                  <h2 className="text-[28px] font-semibold tracking-[-0.025em]">
                    Mizaj kaisa hai, Huzaifa?
                  </h2>
                  <div className="text-[13.5px] text-[var(--m-muted)]">{dateLabel}</div>
                </div>

                <div className="grid grid-cols-[repeat(auto-fit,minmax(160px,1fr))] gap-2.5">
                  {(
                    homeMetrics ?? [
                      {
                        id: "resting_hr_bpm",
                        label: "Resting HR",
                        value: null,
                        unit: "bpm",
                        date: null,
                        delta: null,
                        series: [],
                      },
                      {
                        id: "sleep_min",
                        label: "Sleep",
                        value: null,
                        unit: "min",
                        date: null,
                        delta: null,
                        series: [],
                      },
                      {
                        id: "steps",
                        label: "Steps",
                        value: null,
                        unit: "steps",
                        date: null,
                        delta: null,
                        series: [],
                      },
                      {
                        id: "active_min",
                        label: "Active",
                        value: null,
                        unit: "min",
                        date: null,
                        delta: null,
                        series: [],
                      },
                    ]
                  ).map((metric) => {
                    const formatted = formatHomeMetric(metric);
                    const emptyCard = metric.value == null;
                    const delta = formatHomeDelta(metric);
                    const tone = homeDeltaTone(metric);
                    const series = metric.series ?? [];
                    const points = sparklinePoints(series);
                    const end = sparklineEnd(points);
                    const range = sparklineRange(series);
                    const toneColor =
                      tone === "ok"
                        ? "var(--m-ok)"
                        : tone === "warn"
                          ? "var(--m-warn)"
                          : "var(--m-faint)";
                    return (
                      <div
                        key={metric.id}
                        className={`${homeMetrics ? "home-card" : ""} flex flex-col gap-0.5 rounded-[14px] border border-[var(--m-hair)] bg-[var(--m-glass2)] px-3.5 py-3 shadow-[var(--m-shadow)]`}
                      >
                        <div className="flex items-center text-xs text-[var(--m-muted)]">
                          {metric.label}
                          {delta ? (
                            <span className="ml-auto font-medium" style={{ color: toneColor }}>
                              {delta}
                            </span>
                          ) : null}
                        </div>
                        <div className="flex items-baseline gap-1">
                          <span className="text-[22px] font-semibold tracking-[-0.02em]">
                            {homeMetrics == null ? "…" : formatted.value}
                          </span>
                          {formatted.unit ? (
                            <span className="text-xs text-[var(--m-faint)]">{formatted.unit}</span>
                          ) : null}
                        </div>
                        {points && end ? (
                          <HomeSparkline points={points} end={end} color={toneColor} />
                        ) : null}
                        {homeMetrics == null ? (
                          <div className="mt-1 text-[11.5px] text-[var(--m-faint)]">Loading latest</div>
                        ) : emptyCard ? (
                          <div className="mt-1 text-[11.5px] text-[var(--m-faint)]">No data</div>
                        ) : range ? (
                          <div className="mt-1 flex items-center justify-between text-[11.5px] text-[var(--m-faint)]">
                            <span>{range.start}</span>
                            <span>{range.end}</span>
                          </div>
                        ) : metric.date ? (
                          <div className="mt-1 text-[11.5px] text-[var(--m-faint)]">{metric.date}</div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>

                <div className="flex flex-col gap-2.5">
                  <div className="text-xs font-medium text-[var(--m-faint)]">Try asking</div>
                  <div className="grid grid-cols-[repeat(auto-fit,minmax(220px,1fr))] gap-2.5">
                    {PROMPTS.map((prompt) => (
                      <button
                        key={prompt.text}
                        type="button"
                        onClick={() => void send(prompt.text)}
                        className="prompt-chip flex flex-col gap-2 rounded-[14px] border border-[var(--m-hair)] bg-[var(--m-glass2)] px-3.5 py-3 text-left opacity-[0.78] hover:bg-[var(--m-sel)] hover:opacity-100"
                      >
                        <span className="self-start rounded-md bg-[var(--m-accent-soft)] px-1.5 py-px font-[family-name:var(--font-mono)] text-[11px] text-[var(--m-accent)]">
                          {prompt.tag}
                        </span>
                        <span className="text-[13.5px] leading-[1.45]">{prompt.text}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <Composer
                  input={input}
                  busy={busy}
                  error={error}
                  onChange={setInput}
                  onSubmit={onSubmit}
                  onKeyDown={onComposerKey}
                />
                <p className="-mt-4 text-center text-[11.5px] text-[var(--m-faint)]">
                  Trends and patterns only. Not medical advice.
                </p>
              </div>
            </div>
          ) : (
            <>
              <div ref={listRef} className="flex-1 overflow-y-auto px-6 py-7">
                <div className="mx-auto flex max-w-[780px] flex-col gap-4">
                  {messages.map((m) => (
                    <div key={m.id} className="m-rise flex flex-col gap-2">
                      {m.role === "user" ? (
                        <div className="max-w-[80%] self-end rounded-[14px_14px_4px_14px] border border-[var(--m-hair)] bg-[var(--m-sel)] px-3.5 py-2.5">
                          {m.content}
                        </div>
                      ) : (
                        <>
                          {traceOn && m.tools && m.tools.length > 0 ? (
                            <div className="tool-chip overflow-hidden rounded-xl border border-[var(--m-hair)] bg-[var(--m-glass2)]">
                              <div className="flex items-center gap-2 border-b border-[var(--m-hair)] px-3 py-2 text-xs text-[var(--m-muted)]">
                                <span className="font-medium text-[var(--m-text)]">
                                  {m.tools.length} tool call{m.tools.length === 1 ? "" : "s"}
                                </span>
                              </div>
                              <ul className="font-[family-name:var(--font-mono)] text-xs">
                                {m.tools.map((t) => (
                                  <li
                                    key={t.id}
                                    className="flex items-center gap-2.5 px-3 py-2"
                                    style={{
                                      background:
                                        t.ok === false
                                          ? "color-mix(in srgb, var(--m-bad) 8%, transparent)"
                                          : t.ok
                                            ? "color-mix(in srgb, var(--m-ok) 8%, transparent)"
                                            : "transparent",
                                    }}
                                  >
                                    <span
                                      className="tool-dot h-2 w-2 shrink-0 rounded-full"
                                      style={{
                                        background:
                                          t.ok === false
                                            ? "var(--m-bad)"
                                            : t.ok
                                              ? "var(--m-ok)"
                                              : "var(--m-accent)",
                                      }}
                                    />
                                    <span className="font-medium text-[var(--m-text)]">{t.name}</span>
                                    <span className="min-w-0 flex-1 truncate text-[var(--m-faint)]">
                                      {t.summary ?? formatArgs(t.args)}
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          ) : null}
                          {m.content ? (
                            <div className="text-[14.5px] leading-[1.65]">
                              <MarkdownMessage text={m.content} />
                            </div>
                          ) : busy ? (
                            <div className="text-[14.5px] text-[var(--m-faint)]">…</div>
                          ) : null}
                          {m.chart ? (
                            <ChartPanel chart={m.chart} onPin={() => setPinned(m.chart ?? null)} />
                          ) : null}
                          {m.meta ? (
                            <div className="flex flex-wrap gap-3.5 font-[family-name:var(--font-mono)] text-[11.5px] text-[var(--m-faint)]">
                              <span>{(m.meta.latency_ms / 1000).toFixed(1)} s</span>
                              <span>
                                {m.meta.input_tokens.toLocaleString()} in ·{" "}
                                {m.meta.output_tokens.toLocaleString()} out
                              </span>
                              <span>${m.meta.cost_usd.toFixed(4)}</span>
                              <span>trace {m.meta.trace_id.slice(0, 6)}</span>
                            </div>
                          ) : null}
                        </>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="px-6 pb-4 pt-2">
                <div className="mx-auto max-w-[780px]">
                  <Composer
                    input={input}
                    busy={busy}
                    error={error}
                    onChange={setInput}
                    onSubmit={onSubmit}
                    onKeyDown={onComposerKey}
                  />
                  <p className="mt-2 text-center text-[11.5px] text-[var(--m-faint)]">
                    Trends and patterns only. Not medical advice. Numbers are checked against
                    tool results.
                  </p>
                </div>
              </div>
            </>
          )}
        </main>

        {railOn && !empty ? (
          <aside
            aria-label="Insights"
            className="hidden min-h-0 w-[320px] shrink-0 flex-col gap-5 overflow-y-auto rounded-[18px] border border-[var(--m-hair)] bg-[var(--m-glass)] p-4 shadow-[var(--m-shadow)] backdrop-blur-[24px] xl:flex"
          >
            <div>
              <h2 className="text-[15px] font-semibold">Insights</h2>
              <div className="text-xs text-[var(--m-faint)]">From this conversation</div>
            </div>
            {lastMeta ? (
              <div className="rounded-xl border border-[var(--m-hair)] bg-[var(--m-glass2)] p-3 text-xs text-[var(--m-muted)]">
                Last turn {(lastMeta.latency_ms / 1000).toFixed(1)} s · $
                {lastMeta.cost_usd.toFixed(4)}
              </div>
            ) : (
              <p className="text-xs text-[var(--m-faint)]">
                Charts and turn details appear here after an answer.
              </p>
            )}
            <div className="flex flex-col gap-2.5">
              <div className="flex items-center gap-2">
                <h3 className="text-[13px] font-semibold">Pinned</h3>
                <span className="text-xs text-[var(--m-faint)]">
                  {pinned ? "1 chart" : "0 charts"}
                </span>
              </div>
              {pinned ? (
                <ChartPanel chart={pinned} />
              ) : (
                <p className="text-xs text-[var(--m-faint)]">Pin a chart from the conversation.</p>
              )}
            </div>
          </aside>
        ) : null}
      </div>
    </div>
  );
}

function HomeSparkline({
  points,
  end,
  color,
}: {
  points: string;
  end: { x: number; y: number };
  color: string;
}) {
  return (
    <div className="relative mt-1 h-7 w-full overflow-visible">
      <svg
        aria-hidden
        viewBox="0 0 120 32"
        preserveAspectRatio="none"
        className="spark-draw h-full w-full overflow-visible"
      >
        <polyline
          points={points}
          fill="none"
          stroke="var(--m-accent)"
          strokeWidth="1.5"
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <span
        aria-hidden
        className="spark-end-dot"
        style={{
          left: `${(end.x / 120) * 100}%`,
          top: `${(end.y / 32) * 100}%`,
          background: color,
        }}
      />
    </div>
  );
}

function Composer({
  input,
  busy,
  error,
  onChange,
  onSubmit,
  onKeyDown,
}: {
  input: string;
  busy: boolean;
  error: string | null;
  onChange: (value: string) => void;
  onSubmit: (e: FormEvent) => void;
  onKeyDown: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
}) {
  return (
    <form
      onSubmit={onSubmit}
      className="flex flex-col gap-2.5 rounded-2xl border border-[var(--m-hair)] bg-[var(--m-glass2)] px-3 py-3 pl-4 shadow-[var(--m-shadow)]"
    >
      {error ? (
        <div className="rounded-lg border border-[var(--m-bad)]/30 bg-[var(--m-bad)]/10 px-3 py-2 text-sm text-[var(--m-bad)]">
          {error}
        </div>
      ) : null}
      <label htmlFor="ask" className="sr-only">
        Ask about your health data
      </label>
      <textarea
        id="ask"
        rows={2}
        value={input}
        disabled={busy}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder="Ask about steps, sleep, resting HR, active minutes…"
        className="resize-none border-0 bg-transparent text-[15px] text-[var(--m-text)] outline-none placeholder:text-[var(--m-faint)]"
      />
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex h-8 items-center gap-1.5 rounded-[9px] border border-[var(--m-hair)] bg-[var(--m-chip)] px-2.5 text-[12.5px] text-[var(--m-muted)]">
          Last 90 days
        </span>
        <span className="flex h-8 items-center gap-1.5 rounded-[9px] border border-[var(--m-hair)] bg-[var(--m-chip)] px-2.5 text-[12.5px] text-[var(--m-muted)]">
          All metrics
        </span>
        <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-1.5">
          <span className="flex h-8 items-center rounded-[9px] border border-[var(--m-hair)] bg-[var(--m-chip)] px-2.5 text-[12.5px] font-medium text-[var(--m-text)]">
            Haiku 5.5
          </span>
          <span className="flex h-8 items-center rounded-[9px] border border-[var(--m-hair)] bg-[var(--m-accent-soft)] px-2.5 text-[12.5px] font-medium text-[var(--m-accent)]">
            Up to 4 tools
          </span>
        </div>
        <button
          type="submit"
          aria-label="Send"
          disabled={busy || !input.trim()}
          className="flex h-9 w-9 items-center justify-center rounded-[10px] bg-[var(--m-accent)] text-[var(--m-on-accent)] hover:brightness-110 disabled:opacity-50"
        >
          <svg
            aria-hidden
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M12 19V5M6 11l6-6 6 6" />
          </svg>
        </button>
      </div>
    </form>
  );
}
