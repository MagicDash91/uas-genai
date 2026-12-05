"use client";
/**
 * Live diagram of the LangGraph workflow in backend/app/graph.py.
 * Completed nodes and the edges actually taken are highlighted; the node running now pulses.
 */

type Step = { node: string; data: any };

const W = 118, H = 34;
// Node centres in a 520 x 680 canvas
const POS: Record<string, [number, number]> = {
  START: [240, 18], InputGuard: [240, 74], Router: [240, 146],
  ToolSelection: [165, 222], Retrieve: [165, 290], ContextGuard: [165, 358], Grade: [165, 426], Rewrite: [52, 426], Generate: [165, 494],
  SQLAgent: [295, 360], PythonAgent: [425, 360],
  OutputGuard: [240, 572], END: [240, 640],
};
const LABEL: Record<string, string> = {
  START: "START", InputGuard: "Input guard", Router: "Router", ToolSelection: "Tool selection", Retrieve: "Multi-retrieve", ContextGuard: "Context guard", Grade: "Grade context",
  Rewrite: "Rewrite query", Generate: "Generate", SQLAgent: "SQL agent", PythonAgent: "Python agent",
  OutputGuard: "Output guard", END: "END",
};
const EDGES: [string, string, string?][] = [
  ["START", "InputGuard"], ["InputGuard", "Router", "allowed"], ["InputGuard", "END", "blocked"],
  ["Router", "ToolSelection", "rag"], ["ToolSelection", "Retrieve"], ["Router", "SQLAgent", "sql"], ["Router", "PythonAgent", "python"],
  ["Retrieve", "ContextGuard"], ["ContextGuard", "Grade"], ["Grade", "Generate", "sufficient"], ["Grade", "Rewrite", "weak"], ["Rewrite", "Retrieve"],
  ["Generate", "OutputGuard"], ["SQLAgent", "OutputGuard"], ["PythonAgent", "OutputGuard"], ["OutputGuard", "END"],
];
const MAX_REWRITES = 1; // config.MAX_ITERATIONS

/** Which node runs after the last completed one, mirroring the conditional edges in graph.py. */
export function nextNode(steps: Step[]): string {
  if (!steps.length) return "InputGuard";
  const { node, data } = steps[steps.length - 1];
  const rewrites = steps.filter((s) => s.node === "Rewrite").length;
  switch (node) {
    case "InputGuard": return data?.input_allowed === false ? "END" : "Router";
    case "ToolSelection": return "Retrieve";
    case "Router": return ({ rag: "ToolSelection", sql: "SQLAgent", python: "PythonAgent" } as Record<string, string>)[data?.route] || "ToolSelection";
    case "Retrieve": return "ContextGuard";
    case "ContextGuard": return "Grade";
    case "Grade": return data?.sufficient || rewrites >= MAX_REWRITES ? "Generate" : "Rewrite";
    case "Rewrite": return "Retrieve";
    case "Generate": case "SQLAgent": case "PythonAgent": return "OutputGuard";
    default: return "END";
  }
}

function edgePath(a: string, b: string): string {
  const [x1, y1] = POS[a], [x2, y2] = POS[b];
  if (a === "InputGuard" && b === "END") return `M ${x1 + W / 2} ${y1} C 505 ${y1}, 505 ${y2}, ${x2 + 34} ${y2}`;
  if (a === "Rewrite" && b === "Retrieve") return `M ${x1} ${y1 - H / 2} C ${x1} ${y2}, ${x1 + 20} ${y2}, ${x2 - W / 2} ${y2}`;
  if (a === "Grade" && b === "Rewrite") return `M ${x1 - W / 2} ${y1} L ${x2 + 47} ${y2}`;
  const sy = y1 + (a === "START" ? 12 : H / 2), ey = y2 - (b === "END" ? 12 : H / 2);
  const my = (sy + ey) / 2;
  return `M ${x1} ${sy} C ${x1} ${my}, ${x2} ${my}, ${x2} ${ey}`;
}

export default function GraphView({ steps, running, done }: { steps: Step[]; running: boolean; done: boolean }) {
  const path = ["START", ...steps.map((s) => s.node)];
  const current = running ? nextNode(steps) : null;
  if (done && !running && path[path.length - 1] !== "END") path.push("END");
  const visited = new Set(path);
  const taken = new Set(path.slice(1).map((n, i) => `${path[i]}>${n}`));
  const last = path[path.length - 1];

  return (
    <svg viewBox="0 0 520 680" className="w-full" role="img" aria-label="LangGraph workflow with the current progress">
      <defs>
        {["idle", "on", "next"].map((k) => (
          <marker key={k} id={`arrow-${k}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill={k === "on" ? "#059669" : k === "next" ? "#0e7490" : "#cbd5e1"} />
          </marker>
        ))}
      </defs>
      {EDGES.map(([a, b, label]) => {
        const key = `${a}>${b}`;
        const isNext = current === b && last === a;
        const on = taken.has(key);
        const color = on ? "#059669" : isNext ? "#0e7490" : "#cbd5e1";
        const [x1, y1] = POS[a], [x2, y2] = POS[b];
        const lx = label === "blocked" ? 488 : label === "weak" ? (x1 + x2) / 2 - 4 : (x1 + x2) / 2 + (x2 > x1 ? 14 : x2 < x1 ? -14 : 30);
        const ly = label === "blocked" ? 250 : label === "weak" ? y1 - 24 : (y1 + y2) / 2 + 4;
        return (
          <g key={key}>
            <path d={edgePath(a, b)} fill="none" stroke={color} strokeWidth={on || isNext ? 2.4 : 1.3}
              strokeDasharray={isNext ? "5 4" : a === "Rewrite" || b === "Rewrite" || label === "blocked" ? "4 3" : undefined}
              markerEnd={`url(#arrow-${on ? "on" : isNext ? "next" : "idle"})`}>
              {isNext && <animate attributeName="stroke-dashoffset" from="18" to="0" dur="0.8s" repeatCount="indefinite" />}
            </path>
            {label && <text x={lx} y={ly} textAnchor="middle" fontSize="11" fill={on ? "#047857" : "#94a3b8"}>{label}</text>}
          </g>
        );
      })}
      {Object.entries(POS).map(([n, [x, y]]) => {
        const terminal = n === "START" || n === "END";
        const isCurrent = current === n;
        const isDone = visited.has(n) && !isCurrent;
        const fill = isCurrent ? "#0e7490" : isDone ? "#ecfdf5" : terminal ? "#f1f5f9" : "#ffffff";
        const stroke = isCurrent ? "#0e7490" : isDone ? "#059669" : "#cbd5e1";
        const text = isCurrent ? "#ffffff" : isDone ? "#065f46" : "#64748b";
        const w = n === "Rewrite" ? 94 : terminal ? 70 : W;
        return (
          <g key={n}>
            {isCurrent && (
              <rect x={x - w / 2 - 4} y={y - (terminal ? 16 : H / 2 + 4)} width={w + 8} height={terminal ? 32 : H + 8} rx={12}
                fill="none" stroke="#0e7490" strokeWidth="2">
                <animate attributeName="opacity" values="0.7;0.05;0.7" dur="1.2s" repeatCount="indefinite" />
              </rect>
            )}
            <rect x={x - w / 2} y={y - (terminal ? 12 : H / 2)} width={w} height={terminal ? 24 : H} rx={terminal ? 12 : 8}
              fill={fill} stroke={stroke} strokeWidth={isCurrent || isDone ? 1.8 : 1.2} />
            <text x={x} y={y + 3.5} textAnchor="middle" fontSize="13" fontWeight={isCurrent || isDone ? 600 : 500} fill={text}>
              {isDone && !terminal ? "✓ " : ""}{LABEL[n]}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
