"use client";

import { useEffect, useRef, useState } from "react";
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
import { chartTickBudget, formatChartTick, pickTickValues } from "@/lib/chartAxis";

const TICK = { fill: "var(--m-faint)", fontSize: 11 };

function DateTick({
  x = 0,
  y = 0,
  payload,
  index = 0,
  visibleTicksCount = 1,
}: {
  x?: number;
  y?: number;
  payload?: { value?: string | number };
  index?: number;
  visibleTicksCount?: number;
}) {
  const first = index === 0;
  const last = index === visibleTicksCount - 1;
  return (
    <text
      x={x}
      y={y}
      dy={12}
      textAnchor={first ? "start" : last ? "end" : "middle"}
      fill="var(--m-faint)"
      fontSize={11}
    >
      {formatChartTick(payload?.value ?? "")}
    </text>
  );
}

export function ChartPanel({
  chart,
  onPin,
}: {
  chart: ChartSpec;
  onPin?: () => void;
}) {
  const frameRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(640);
  const data =
    chart.series[0]?.points.map((p) => ({
      x: p.x,
      y: p.y,
    })) ?? [];
  const ticks = pickTickValues(
    data.map((point) => point.x),
    chartTickBudget(width, data.length),
  );

  useEffect(() => {
    const node = frameRef.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const xAxis = (
    <XAxis
      dataKey="x"
      ticks={ticks}
      interval={0}
      minTickGap={20}
      tick={<DateTick />}
      tickMargin={8}
      height={32}
      padding={{ left: 4, right: 4 }}
    />
  );

  return (
    <figure className="m-rise rounded-[14px] border border-[var(--m-hair)] bg-[var(--m-glass2)] p-4">
      <div className="mb-3 flex items-start gap-3">
        <figcaption className="text-sm font-semibold text-[var(--m-text)]">
          {chart.title}
        </figcaption>
        {onPin ? (
          <button
            type="button"
            onClick={onPin}
            className="ml-auto flex h-[30px] items-center gap-1.5 rounded-lg border border-[var(--m-hair)] px-2.5 text-xs text-[var(--m-text)] hover:bg-[var(--m-chip)]"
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
      <div ref={frameRef} className="h-60 w-full min-w-0 overflow-visible">
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === "bar" ? (
            <BarChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
              <CartesianGrid stroke="var(--m-grid)" vertical={false} />
              {xAxis}
              <YAxis tick={TICK} width={36} />
              <Tooltip labelFormatter={(label) => formatChartTick(String(label))} />
              <Bar dataKey="y" fill="var(--m-accent)" radius={4} />
            </BarChart>
          ) : chart.type === "scatter" ? (
            <ScatterChart margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
              <CartesianGrid stroke="var(--m-grid)" />
              <XAxis
                dataKey="x"
                type={typeof data[0]?.x === "number" ? "number" : "category"}
                ticks={typeof data[0]?.x === "number" ? undefined : ticks}
                interval={0}
                minTickGap={20}
                tick={<DateTick />}
                tickMargin={8}
                height={32}
                padding={{ left: 4, right: 4 }}
              />
              <YAxis dataKey="y" tick={TICK} width={36} />
              <Tooltip labelFormatter={(label) => formatChartTick(String(label))} />
              <Scatter data={data} fill="var(--m-accent)" />
            </ScatterChart>
          ) : (
            <LineChart data={data} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
              <CartesianGrid stroke="var(--m-grid)" vertical={false} />
              {xAxis}
              <YAxis tick={TICK} width={36} />
              <Tooltip labelFormatter={(label) => formatChartTick(String(label))} />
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
