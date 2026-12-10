"use client";
import { useMemo, useState } from "react";

export type Src = { kind: string; name: string; url: string; region: string | null };

const KINDS: [string, string, string][] = [
  ["media", "📰", "Онлайн-ЗМІ"],
  ["telegram", "✈️", "Telegram"],
  ["youtube", "▶️", "YouTube"],
];
const PAGE = 100;

export default function Catalog({ sources }: { sources: Src[] }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<string>("all");
  const [limit, setLimit] = useState(PAGE);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const s of sources) c[s.kind] = (c[s.kind] ?? 0) + 1;
    return c;
  }, [sources]);

  const list = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return sources.filter((s) =>
      (kind === "all" || s.kind === kind) &&
      (!needle || s.name.toLowerCase().includes(needle) || s.url.toLowerCase().includes(needle) ||
        (s.region ?? "").toLowerCase().includes(needle)));
  }, [sources, q, kind]);

  const fmt = (n: number) => n.toLocaleString("uk-UA");
  const host = (u: string) => u.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");

  return (
    <div>
      <div className="catalog-counters">
        <button className={kind === "all" ? "on" : ""} onClick={() => { setKind("all"); setLimit(PAGE); }}>
          <b>{fmt(sources.length)}</b><span>усього</span>
        </button>
        {KINDS.map(([k, icon, label]) => (
          <button key={k} className={kind === k ? "on" : ""} onClick={() => { setKind(k); setLimit(PAGE); }}>
            <b>{fmt(counts[k] ?? 0)}</b><span>{icon} {label}</span>
          </button>
        ))}
      </div>
      <form className="demo" onSubmit={(e) => e.preventDefault()}>
        <input value={q} onChange={(e) => { setQ(e.target.value); setLimit(PAGE); }}
          placeholder="Пошук за назвою, сайтом або регіоном" aria-label="Пошук джерела" />
      </form>
      <p className="muted">Знайдено: {fmt(list.length)}</p>
      <table className="catalog">
        <thead><tr><th>Джерело</th><th>Тип</th><th>Регіон</th></tr></thead>
        <tbody>
          {list.slice(0, limit).map((s) => {
            const k = KINDS.find(([x]) => x === s.kind);
            return (
              <tr key={s.kind + s.url}>
                <td><a href={s.url} target="_blank" rel="noopener nofollow">{s.name}</a>
                  <div className="muted small">{host(s.url)}</div></td>
                <td>{k ? `${k[1]} ${k[2]}` : s.kind}</td>
                <td>{s.region ?? "Україна"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {list.length > limit && (
        <p style={{ textAlign: "center", marginTop: 20 }}>
          <button className="btn btn-primary" onClick={() => setLimit(limit + PAGE)}>
            Показати ще ({fmt(list.length - limit)})
          </button>
        </p>
      )}
    </div>
  );
}
