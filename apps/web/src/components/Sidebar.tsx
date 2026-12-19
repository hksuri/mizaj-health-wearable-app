"use client";

import { LogoMark, Wordmark } from "@/components/LogoMark";
import { groupSessions, type StoredSession } from "@/lib/sessions";

export function Sidebar({
  sessions,
  activeId,
  query,
  onQuery,
  onNewChat,
  onSelect,
  onClose,
  nowMs,
}: {
  sessions: StoredSession[];
  activeId: string | null;
  query: string;
  onQuery: (value: string) => void;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onClose?: () => void;
  nowMs: number | null;
}) {
  const filtered = query.trim()
    ? sessions.filter((s) => s.title.toLowerCase().includes(query.trim().toLowerCase()))
    : sessions;
  const groups = nowMs == null ? [] : groupSessions(filtered, nowMs);

  return (
    <nav
      aria-label="Primary"
      className="flex h-full min-h-0 w-full flex-col gap-3.5 rounded-[18px] border border-[var(--m-hair)] bg-[var(--m-glass)] p-3 text-[13px] leading-[1.45] text-[var(--m-text)] shadow-[var(--m-shadow)] backdrop-blur-[24px]"
    >
      <div className="flex items-center gap-2.5 px-1 py-0.5">
        <div className="flex h-[30px] w-[30px] items-center justify-center rounded-[9px] bg-[var(--m-accent-soft)] text-[var(--m-accent)]">
          <LogoMark size={18} />
        </div>
        <Wordmark />
        <span className="ml-auto rounded-md bg-[var(--m-chip)] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[11px] text-[var(--m-faint)]">
          local
        </span>
        {onClose ? (
          <button
            type="button"
            aria-label="Close sidebar"
            onClick={onClose}
            className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--m-muted)] hover:bg-[var(--m-chip)] lg:hidden"
          >
            ×
          </button>
        ) : null}
      </div>

      <button
        type="button"
        onClick={onNewChat}
        className="flex h-10 items-center gap-2 rounded-[11px] border border-[var(--m-hair)] bg-[var(--m-glass2)] px-3 font-medium text-[var(--m-text)] shadow-[var(--m-shadow)] hover:bg-[var(--m-sel)]"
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
          <path d="M12 5v14M5 12h14" />
        </svg>
        New chat
        <span className="ml-auto font-[family-name:var(--font-mono)] text-[11px] text-[var(--m-faint)]">
          ⌘N
        </span>
      </button>

      <label className="relative flex h-9 items-center gap-2 rounded-[10px] border border-[var(--m-hair)] bg-[var(--m-input)] px-2.5 text-[var(--m-faint)]">
        <svg
          aria-hidden
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        >
          <circle cx="11" cy="11" r="6.5" />
          <path d="M20 20l-4-4" />
        </svg>
        <span className="sr-only">Search chats</span>
        <input
          id="chat-search"
          type="search"
          value={query}
          onChange={(e) => onQuery(e.target.value)}
          placeholder="Search chats"
          className="min-w-0 flex-1 border-0 bg-transparent text-[var(--m-text)] outline-none placeholder:text-[var(--m-faint)]"
        />
        <span className="font-[family-name:var(--font-mono)] text-[11px]">⌘K</span>
      </label>

      <div className="flex flex-col gap-0.5">
        <div className="flex h-9 items-center gap-2.5 rounded-[9px] bg-[var(--m-accent-soft)] px-2.5 font-medium text-[var(--m-text)]">
          <svg
            aria-hidden
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="var(--m-accent)"
            strokeWidth="1.7"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M4 5h16v11H9l-5 4z" />
          </svg>
          Chat
        </div>
      </div>

      <div className="mx-1 h-px bg-[var(--m-hair)]" />

      <div className="flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto">
        {groups.length === 0 ? (
          <p className="px-2.5 text-[12px] text-[var(--m-faint)]">
            {query.trim() ? "No chats match that search." : "Your chats will show up here."}
          </p>
        ) : (
          groups.map((group) => (
            <div key={group.label} className="flex flex-col gap-px">
              <div className="px-2.5 pb-1 text-[11.5px] font-medium text-[var(--m-faint)]">
                {group.label}
              </div>
              {group.items.map((item) => {
                const active = item.id === activeId;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelect(item.id)}
                    className="flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-left hover:bg-[var(--m-chip)]"
                    style={{
                      background: active ? "var(--m-sel)" : "transparent",
                      color: active ? "var(--m-text)" : "var(--m-muted)",
                      fontWeight: active ? 500 : 400,
                    }}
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
                      className="shrink-0"
                    >
                      <path d="M4 5h16v11H9l-5 4z" />
                    </svg>
                    <span className="min-w-0 truncate">{item.title}</span>
                  </button>
                );
              })}
            </div>
          ))
        )}
      </div>

      <div className="flex flex-col gap-2 rounded-xl border border-[var(--m-hair)] bg-[var(--m-chip)] p-2.5">
        <div className="flex items-center gap-2 text-xs font-medium">
          <span className="h-[7px] w-[7px] rounded-full bg-[var(--m-ok)]" />
          Local gold · ready to query
        </div>
        <div className="text-[11.5px] text-[var(--m-faint)]">
          Steps, active minutes, resting HR, sleep
        </div>
        <div className="flex flex-wrap gap-1.5">
          <span className="rounded-md bg-[var(--m-glass2)] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[11px] text-[var(--m-muted)]">
            127.0.0.1
          </span>
        </div>
      </div>

      <div className="flex items-center gap-2.5 px-1 py-0.5">
        <div
          aria-hidden
          className="flex h-8 w-8 items-center justify-center rounded-full bg-[var(--m-accent)] text-[13px] font-semibold text-[var(--m-on-accent)]"
        >
          H
        </div>
        <div className="min-w-0">
          <div className="font-medium">Huzaifa</div>
          <div className="text-[11.5px] text-[var(--m-faint)]">Local session</div>
        </div>
      </div>
    </nav>
  );
}
