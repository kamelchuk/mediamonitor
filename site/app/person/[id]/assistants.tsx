"use client";
import { useState } from "react";

type A = { total: number; by_kind: Record<string, number>; items: { full_name: string; kind: string }[]; source: string };

const SHORT: Record<string, string> = {
  "На громадських засадах": "на громадських засадах",
  "За строковим трудовим договором на постійній основі": "на постійній основі",
  "За строковим трудовим договором за сумісництвом": "за сумісництвом",
};
const short = (k: string) => SHORT[k] ?? (k.includes("державну службу") ? "держслужбовці" : k);

export default function Assistants({ data }: { data: A }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<string | null>(null);
  const kinds = Object.entries(data.by_kind).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...kinds.map(([, n]) => n));
  const list = data.items.filter((a) => !kind || a.kind === kind);
  return (
    <section className="td-card ps-sec">
      <h3>Помічники-консультанти</h3>
      {data.total === 0 ? <p className="muted">У відкритих даних Ради помічників не вказано.</p> : (
        <>
          <p className="td-hint">Усього {data.total}. Натисніть на тип, щоб відфільтрувати список.</p>
          <ul className="sc-bars">
            {kinds.map(([k, n]) => (
              <li key={k}>
                <button className={`ps-kind${kind === k ? " on" : ""}`} onClick={() => { setKind(kind === k ? null : k); setOpen(true); }} aria-pressed={kind === k}>
                  <div className="sc-bars-head"><span>{short(k)}</span><b>{n}</b></div>
                  <div className="sc-track"><div className="sc-fill" style={{ width: `${(n / max) * 100}%` }} /></div>
                </button>
              </li>
            ))}
          </ul>
          <button className="fd-reset" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "Сховати список" : `Показати всіх (${list.length})`}</button>
          {open && (
            <ul className="ps-plain" style={{ marginTop: 10 }}>
              {list.map((a) => <li key={a.full_name + a.kind}>{a.full_name}<small>{short(a.kind)}</small></li>)}
            </ul>
          )}
          <p className="fd-foot" style={{ marginTop: 10 }}>Джерело: <a href={data.source} target="_blank" rel="noopener">відкриті дані Верховної Ради</a></p>
        </>
      )}
    </section>
  );
}
