"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { ChartSpec } from "@/lib/chat";

export function ChartPanel({
  chart,
  onPin,
}: {
  chart: ChartSpec;
  onPin?: () => void;
}) {
  const data =
    chart.series[0]?.points.map((p) => ({
      x: p.x,
      y: p.y,
    })) ?? [];

  return (
    <figure className="rounded-[14px] border border-[var(--m-hair)] bg-[var(--m-glass2)] p-4">
      <div className="mb-3 flex items-start gap-3">
        <figcaption className="text-sm font-semibold text-[var(--m-text)]">
          {chart.title}
        </figcaption>
        {onPin ? (
          <button
            type="button"
            onClick={onPin}
            className="ml-auto flex h-[30px] items-center gap-1.5 rounded-lg border border-[var(--m-hair)] px-2.5 text-xs text-[var(--m-text)]"
          >
            <svg
              aria-hidden
              width="13"
              height="13"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M9 4h6l-1 6 4 3H6l4-3zM12 13v8" />
            </svg>
            Pin
          </button>
        ) : null}
      </div>
      <div className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === "bar" ? (
            <BarChart data={data}>
              <CartesianGrid stroke="var(--m-grid)" vertical={false} />
              <XAxis dataKey="x" tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <YAxis tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="y" fill="var(--m-accent)" radius={4} />
            </BarChart>
          ) : chart.type === "scatter" ? (
            <ScatterChart>
              <CartesianGrid stroke="var(--m-grid)" />
              <XAxis dataKey="x" tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <YAxis dataKey="y" tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <Tooltip />
              <Scatter data={data} fill="var(--m-accent)" />
            </ScatterChart>
          ) : (
            <LineChart data={data}>
              <CartesianGrid stroke="var(--m-grid)" vertical={false} />
              <XAxis dataKey="x" tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <YAxis tick={{ fill: "var(--m-faint)", fontSize: 11 }} />
              <Tooltip />
              <Line
                type="monotone"
                dataKey="y"
                stroke="var(--m-accent)"
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          )}
        </ResponsiveContainer>
      </div>
      <div className="mt-2 font-[family-name:var(--font-mono)] text-[11px] text-[var(--m-faint)]">
        {chart.type} · {data.length} points · {chart.y.label}
      </div>
    </figure>
  );
}
