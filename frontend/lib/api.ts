export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8030";

export async function getJSON<T = any>(path: string): Promise<T> {
  const r = await fetch(`${API}${path}`, { cache: "no-store" });
  if (!r.ok) throw new Error((await r.text()) || r.statusText);
  return r.json();
}

export async function postJSON<T = any>(path: string, body: unknown): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.json();
}

export async function upload<T = any>(path: string, file: File): Promise<T> {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`${API}${path}`, { method: "POST", body: fd });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch { /* not json */ }
    throw new Error(msg);
  }
  return r.json();
}

/** POST + Server-Sent Events: calls onEvent for every `data: {...}` message until the stream ends. */
export async function streamSSE(path: string, body: unknown, onEvent: (e: any) => void): Promise<void> {
  const r = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  if (!r.ok || !r.body) throw new Error((await r.text()) || r.statusText);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const line = raw.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)));
    }
  }
}

export const usd = (v?: number | null) =>
  v == null ? "-" : v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(2)}`;
export const num = (v?: number | null, d = 0) =>
  v == null ? "-" : v.toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
