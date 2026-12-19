import type { ChatMessage } from "@/lib/chat";

export type StoredSession = {
  id: string;
  title: string;
  updatedAt: string;
  messages: ChatMessage[];
};

const STORAGE_KEY = "mizaj-sessions";
const listeners = new Set<() => void>();
const EMPTY_SESSIONS: StoredSession[] = [];
let cachedRaw: string | null = null;
let cachedSessions: StoredSession[] = EMPTY_SESSIONS;

function emit() {
  for (const listener of listeners) listener();
}

export function subscribeSessions(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function loadSessions(): StoredSession[] {
  if (typeof window === "undefined") return EMPTY_SESSIONS;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === cachedRaw) return cachedSessions;
    cachedRaw = raw;
    if (!raw) {
      cachedSessions = EMPTY_SESSIONS;
      return cachedSessions;
    }
    const parsed = JSON.parse(raw) as StoredSession[];
    cachedSessions = Array.isArray(parsed) ? parsed : EMPTY_SESSIONS;
    return cachedSessions;
  } catch {
    cachedSessions = EMPTY_SESSIONS;
    return cachedSessions;
  }
}

export function getServerSessions(): StoredSession[] {
  return EMPTY_SESSIONS;
}

export function saveSessions(sessions: StoredSession[]) {
  const raw = JSON.stringify(sessions);
  window.localStorage.setItem(STORAGE_KEY, raw);
  cachedRaw = raw;
  cachedSessions = sessions;
  emit();
}

export function upsertSession(
  sessions: StoredSession[],
  next: StoredSession,
): StoredSession[] {
  const rest = sessions.filter((s) => s.id !== next.id);
  return [next, ...rest].sort(
    (a, b) => Date.parse(b.updatedAt) - Date.parse(a.updatedAt),
  );
}

export function sessionTitle(messages: ChatMessage[]): string {
  const first = messages.find((m) => m.role === "user")?.content.trim();
  if (!first) return "New chat";
  return first.length > 42 ? `${first.slice(0, 42)}…` : first;
}

export function groupSessions(
  sessions: StoredSession[],
  nowMs: number,
): {
  label: string;
  items: StoredSession[];
}[] {
  const now = new Date(nowMs);
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;
  const startWeek = startToday - 6 * 86_400_000;
  const buckets: Record<string, StoredSession[]> = {
    Today: [],
    Yesterday: [],
    "Previous 7 days": [],
    Earlier: [],
  };
  for (const session of sessions) {
    const t = Date.parse(session.updatedAt);
    if (t >= startToday) buckets.Today.push(session);
    else if (t >= startYesterday) buckets.Yesterday.push(session);
    else if (t >= startWeek) buckets["Previous 7 days"].push(session);
    else buckets.Earlier.push(session);
  }
  return Object.entries(buckets)
    .filter(([, items]) => items.length > 0)
    .map(([label, items]) => ({ label, items }));
}
