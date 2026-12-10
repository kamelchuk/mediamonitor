"use client";
import { useState } from "react";

type Hit = { url: string; title: string; source: string; kind: string; published_at: string };
type Res = { total: number; days: number; items: Hit[] };
const PERIODS: [number, string][] = [[1, "за день"], [7, "за тиждень"], [30, "за місяць"], [90, "за 3 місяці"], [365, "за 12 місяців"]];
const API = process.env.NEXT_PUBLIC_API_URL ?? "https://api.mediamonitor.org.ua";

export default function Demo() {
  const [q, setQ] = useState("");
  const [days, setDays] = useState(7);
  const [res, setRes] = useState<Res | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    try {
      const r = await fetch(`${API}/search?q=${encodeURIComponent(q)}&days=${days}&limit=10`);
      setRes(r.ok ? await r.json() : { total: 0, days, items: [] });
    } catch {
      setRes({ total: 0, days, items: [] });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <form className="demo" onSubmit={run}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Наприклад: Укргазбанк або Віталій Кличко" />
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Період">
          {PERIODS.map(([d, l]) => <option key={d} value={d}>{l}</option>)}
        </select>
        <button className="btn btn-primary" disabled={busy}>{busy ? "Шукаю…" : "Знайти згадки"}</button>
      </form>
      {res && <p><b>Знайдено: {res.total.toLocaleString("uk-UA")}</b>{res.total > res.items.length ? ` (показано ${res.items.length} найсвіжіших)` : ""}</p>}
      {res && res.items.length > 0 && (
        <ul className="results">
          {res.items.map((h) => (
            <li key={h.url}>
              <span className="badge">{h.kind === "telegram" ? "Telegram" : "ЗМІ"}</span>
              <a href={h.url} target="_blank" rel="noopener">{h.title}</a>{" "}
              <span className="muted">— {h.source}, {new Date(h.published_at).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" })}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
