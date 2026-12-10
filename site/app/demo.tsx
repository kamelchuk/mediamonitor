"use client";
import { useState } from "react";

type Hit = { url: string; title: string; source: string; kind: string; published_at: string };
const API = process.env.NEXT_PUBLIC_API_URL ?? "https://api.mediamonitor.org.ua";

export default function Demo() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    try {
      const r = await fetch(`${API}/search?q=${encodeURIComponent(q)}&limit=10`);
      setHits(r.ok ? await r.json() : []);
    } catch {
      setHits([]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <form className="demo" onSubmit={run}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Наприклад: Укргазбанк або Віталій Кличко" />
        <button className="btn btn-primary" disabled={busy}>{busy ? "Шукаю…" : "Знайти згадки"}</button>
      </form>
      {hits && (hits.length === 0 ? <p className="muted">За останні 7 днів нічого не знайдено.</p> : (
        <ul className="results">
          {hits.map((h) => (
            <li key={h.url}>
              <span className="badge">{h.kind === "telegram" ? "Telegram" : "ЗМІ"}</span>
              <a href={h.url} target="_blank" rel="noopener">{h.title}</a>{" "}
              <span className="muted">— {h.source}, {new Date(h.published_at).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" })}</span>
            </li>
          ))}
        </ul>
      ))}
    </div>
  );
}
