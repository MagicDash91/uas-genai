"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getJSON } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Copilot", hint: "Ask questions" },
  { href: "/auto", label: "Auto Analysis", hint: "One-click churn review" },
  { href: "/data", label: "Dataset", hint: "Profile & quality" },
  { href: "/knowledge", label: "Knowledge Base", hint: "PDF / PPTX for RAG" },
  { href: "/eval", label: "Evaluation", hint: "DeepEval dashboard" },
  { href: "/cdc", label: "Live CDC", hint: "Debezium + Kafka streams" },
];

export default function Nav() {
  const path = usePathname();
  const [health, setHealth] = useState<any>(null);
  const [down, setDown] = useState(false);
  useEffect(() => {
    getJSON("/api/health").then(setHealth).catch(() => setDown(true));
  }, []);

  return (
    <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
      <div className="px-5 py-5">
        <div className="flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-brand text-sm font-bold text-white">C</div>
          <div>
            <div className="text-sm font-semibold leading-tight text-ink">Churn Copilot</div>
            <div className="text-[11px] text-ink-mute">Telco retention analytics</div>
          </div>
        </div>
      </div>
      <nav className="flex-1 space-y-0.5 px-3">
        {LINKS.map((l) => {
          const active = l.href === "/" ? path === "/" : path.startsWith(l.href);
          return (
            <Link key={l.href} href={l.href}
              className={`block rounded-lg px-3 py-2 transition ${active ? "bg-brand-soft text-brand-dark" : "text-ink-soft hover:bg-slate-50"}`}>
              <div className="text-sm font-medium">{l.label}</div>
              <div className="text-[11px] text-ink-mute">{l.hint}</div>
            </Link>
          );
        })}
      </nav>
      <div className="border-t border-slate-100 px-5 py-4 text-[11px] leading-relaxed text-ink-mute">
        {down ? (
          <span className="text-rose-600">Backend offline - start it on :8030</span>
        ) : health ? (
          <>
            <div>LLM <span className="font-mono text-ink-soft">{health.model}</span></div>
            <div>Judge <span className="font-mono text-ink-soft">{health.judge_model}</span></div>
            <div>{health.rows?.toLocaleString()} customers · {health.documents} documents</div>
          </>
        ) : "Connecting…"}
      </div>
    </aside>
  );
}
