export type ChartSpec = {
  type: "line" | "bar" | "scatter";
  title: string;
  x: { field: string; label: string; kind: string };
  y: { label: string };
  series: { name: string; points: { x: string | number; y: number }[] }[];
};

export type ToolChip = {
  id: string;
  name: string;
  args: unknown;
  ok?: boolean;
  summary?: string;
};

export type TurnMeta = {
  trace_id: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  tools?: ToolChip[];
  chart?: ChartSpec;
  meta?: TurnMeta;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type LatestMetric = {
  id: string;
  label: string;
  value: number | null;
  unit: string | null;
  date: string | null;
  delta: number | null;
  series: { date: string; value: number }[];
};

export async function fetchLatestMetrics(): Promise<LatestMetric[]> {
  const res = await fetch(`${API_URL}/api/metrics/latest`);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  const body = (await res.json()) as { metrics: LatestMetric[] };
  return body.metrics;
}

export function formatHomeMetric(metric: LatestMetric): { value: string; unit: string } {
  if (metric.value == null) return { value: "—", unit: "" };
  if (metric.id === "sleep_min") {
    const total = Math.round(metric.value);
    const hours = Math.floor(total / 60);
    const minutes = total % 60;
    return { value: `${hours}h ${minutes}m`, unit: "" };
  }
  if (metric.id === "resting_hr_bpm") {
    const text = Number.isInteger(metric.value)
      ? String(metric.value)
      : metric.value.toFixed(1);
    return { value: text, unit: "bpm" };
  }
  if (metric.id === "steps") {
    return { value: Math.round(metric.value).toLocaleString("en-US"), unit: "/day" };
  }
  if (metric.id === "active_min") {
    return { value: String(Math.round(metric.value)), unit: "min/day" };
  }
  return { value: String(metric.value), unit: metric.unit ?? "" };
}

function signed(n: number, digits: number): string {
  const abs = Math.abs(n).toFixed(digits);
  if (n > 0) return `+${abs}`;
  if (n < 0) return `−${abs}`;
  return digits === 0 ? "0" : (0).toFixed(digits);
}

export function formatHomeDelta(metric: LatestMetric): string | null {
  if (metric.delta == null) return null;
  if (metric.id === "sleep_min") {
    const minutes = Math.round(metric.delta);
    if (minutes > 0) return `+${minutes}m`;
    if (minutes < 0) return `−${Math.abs(minutes)}m`;
    return "0m";
  }
  if (metric.id === "steps") return `${signed(metric.delta, 0)}%`;
  if (metric.id === "resting_hr_bpm") return `${signed(metric.delta, 1)}%`;
  if (metric.id === "active_min") return signed(metric.delta, 0);
  return signed(metric.delta, 1);
}

export function homeDeltaTone(metric: LatestMetric): "ok" | "warn" | "faint" {
  if (metric.delta == null || metric.delta === 0) return "faint";
  const improved =
    metric.id === "resting_hr_bpm" ? metric.delta < 0 : metric.delta > 0;
  return improved ? "ok" : "warn";
}

const SPARK_WIDTH = 120;
const SPARK_PAD_X = 4;

export function sparklinePoints(series: { value: number }[]): string {
  if (series.length < 2) return "";
  const values = series.map((p) => p.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const inner = SPARK_WIDTH - SPARK_PAD_X * 2;
  return values
    .map((value, i) => {
      const x = SPARK_PAD_X + (i / (values.length - 1)) * inner;
      const y = 30 - ((value - min) / span) * 26;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function formatSparkDate(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!match) return iso;
  return `${match[2]}/${match[3]}`;
}

export function sparklineRange(
  series: { date: string }[],
): { start: string; end: string } | null {
  if (series.length < 2) return null;
  return {
    start: formatSparkDate(series[0].date),
    end: formatSparkDate(series[series.length - 1].date),
  };
}

export function sparklineEnd(points: string): { x: number; y: number } | null {
  const last = points.trim().split(/\s+/).at(-1);
  if (!last) return null;
  const [xText, yText] = last.split(",");
  const x = Number(xText);
  const y = Number(yText);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  return { x, y };
}

export async function streamChat(
  message: string,
  sessionId: string | null,
  onEvent: (event: string, data: unknown) => void,
): Promise<string | null> {
  const res = await fetch(`${API_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  if (!res.ok || !res.body) {
    const detail = await res.text();
    throw new Error(detail || `HTTP ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let nextSession: string | null = sessionId;
  let eventName = "message";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n");
    buffer = parts.pop() ?? "";
    for (const line of parts) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        const raw = line.slice(5).trim();
        try {
          const data = JSON.parse(raw) as unknown;
          onEvent(eventName, data);
          if (
            eventName === "session" &&
            data &&
            typeof data === "object" &&
            "session_id" in data
          ) {
            nextSession = String((data as { session_id: string }).session_id);
          }
        } catch {
          // ignore malformed chunk
        }
        eventName = "message";
      }
    }
  }
  return nextSession;
}
