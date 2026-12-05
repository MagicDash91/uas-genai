"use client";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

const COLORS = ["#0e7490", "#f59e0b", "#6366f1", "#10b981"];
const axis = { fontSize: 11, fill: "#64748b" };

export type ChartSpec = { type: "bar" | "line"; x: string; y: string[]; data: Record<string, any>[] };

export function SpecChart({ spec, height = 260 }: { spec: ChartSpec; height?: number }) {
  const Chart = spec.type === "line" ? LineChart : BarChart;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <Chart data={spec.data} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
        <XAxis dataKey={spec.x} tick={axis} interval={0} angle={spec.data.length > 6 ? -20 : 0} textAnchor={spec.data.length > 6 ? "end" : "middle"} height={spec.data.length > 6 ? 50 : 30} />
        <YAxis tick={axis} width={48} />
        <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8 }} />
        {spec.y.length > 1 && <Legend wrapperStyle={{ fontSize: 11 }} />}
        {spec.y.map((k, i) =>
          spec.type === "line"
            ? <Line key={k} dataKey={k} stroke={COLORS[i]} strokeWidth={2} dot={{ r: 3 }} />
            : <Bar key={k} dataKey={k} fill={COLORS[i]} radius={[4, 4, 0, 0]} maxBarSize={48} />
        )}
      </Chart>
    </ResponsiveContainer>
  );
}

export function StackedHistogram({ data, height = 220 }: { data: { bin: string; stayed: number; churned: number }[]; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
        <XAxis dataKey="bin" tick={axis} />
        <YAxis tick={axis} width={44} />
        <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8 }} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        <Bar dataKey="stayed" stackId="a" fill="#94a3b8" name="Stayed" />
        <Bar dataKey="churned" stackId="a" fill="#e11d48" name="Churned" radius={[3, 3, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Horizontal bars of 0-1 scores with a threshold line (DeepEval metric means). */
export function ScoreChart({ data, threshold = 0.7, height }: {
  data: { name: string; value: number | null }[]; threshold?: number; height?: number;
}) {
  const rows = data.map((d) => ({ ...d, value: d.value ?? 0 }));
  return (
    <ResponsiveContainer width="100%" height={height ?? Math.max(160, rows.length * 34 + 30)}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
        <XAxis type="number" domain={[0, 1]} tick={axis} />
        <YAxis type="category" dataKey="name" tick={axis} width={170} />
        <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8 }} formatter={(v) => (typeof v === "number" ? v.toFixed(3) : String(v ?? ""))} />
        <ReferenceLine x={threshold} stroke="#475569" strokeDasharray="4 3" />
        <Bar dataKey="value" radius={[0, 4, 4, 0]} maxBarSize={18}>
          {rows.map((r, i) => <Cell key={i} fill={r.value >= threshold ? "#10b981" : "#f43f5e"} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
