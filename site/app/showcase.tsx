"use client";
import { useEffect, useState } from "react";

export type Showcase = {
  sources: { media: number; telegram: number; youtube: number };
  networks: string[];
  regions: number;
  mentions: { total: number; day: number; month: number };
  by_kind_day: Record<string, number>;
  daily: { date: string; n: number }[];
  top_sources: { name: string; kind: string; n: number }[];
  latest: { title: string; url: string; source: string; kind: string; published_at: string }[];
  last_collected_at: string | null;
};

const API = process.env.NEXT_PUBLIC_API_URL ?? "https://api.mediamonitor.org.ua";
const KIND: Record<string, [string, string]> = {
  media: ["📰", "Онлайн-ЗМІ"], telegram: ["✈️", "Telegram"], youtube: ["▶️", "YouTube"],
  bluesky: ["🦋", "Bluesky"], threads: ["🧵", "Threads"], rada: ["🏛", "Стенограми Ради"],
};
const MONTHS = ["січ", "лют", "бер", "квіт", "трав", "черв", "лип", "серп", "вер", "жовт", "лист", "груд"];
const fmt = (n: number) => n.toLocaleString("uk-UA");
const dayLabel = (iso: string) => { const d = new Date(iso + "T12:00:00"); return `${d.getDate()} ${MONTHS[d.getMonth()]}`; };

function ago(iso: string | null, now: number): string {
  if (!iso) return "";
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000));
  if (m < 1) return "щойно";
  if (m < 60) return `${m} хв тому`;
  const h = Math.round(m / 60);
  return h < 24 ? `${h} год тому` : `${Math.round(h / 24)} дн тому`;
}

function Daily({ data }: { data: Showcase["daily"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((d) => d.n));
  const h = 160;
  const bw = 100 / data.length;
  return (
    <div className="sc-chart" onMouseLeave={() => setHover(null)}>
      <div className="sc-ymax">{fmt(max)}</div>
      <svg viewBox={`0 0 100 ${h}`} preserveAspectRatio="none" role="img"
        aria-label="Кількість зібраних матеріалів за кожен із 30 днів">
        <line x1="0" x2="100" y1={h - 0.5} y2={h - 0.5} className="sc-base" />
        {data.map((d, i) => {
          const bh = Math.max(d.n ? 2 : 0, (d.n / max) * (h - 8));
          return (
            <g key={d.date} onMouseEnter={() => setHover(i)}>
              <rect x={i * bw} y="0" width={bw} height={h} fill="transparent" />
              <rect x={i * bw + bw * 0.15} y={h - bh} width={bw * 0.7} height={bh} rx="0.6"
                className={hover === i ? "sc-bar on" : "sc-bar"} />
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <div className="sc-tip" style={{ left: `${(hover + 0.5) * bw}%` }}>
          <b>{fmt(data[hover].n)}</b> матеріалів<br />{dayLabel(data[hover].date)}
        </div>
      )}
      <div className="sc-x">
        <span>{dayLabel(data[0].date)}</span>
        <span>{dayLabel(data[Math.floor(data.length / 2)].date)}</span>
        <span>сьогодні</span>
      </div>
      <table className="sr-only">
        <caption>Матеріалів за день</caption>
        <tbody>{data.map((d) => <tr key={d.date}><td>{d.date}</td><td>{d.n}</td></tr>)}</tbody>
      </table>
    </div>
  );
}

function Bars({ rows }: { rows: { label: string; n: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.n));
  return (
    <ul className="sc-bars">
      {rows.map((r) => (
        <li key={r.label} title={`${r.label}: ${fmt(r.n)}`}>
          <div className="sc-bars-head"><span>{r.label}</span><b>{fmt(r.n)}</b></div>
          <div className="sc-track"><div className="sc-fill" style={{ width: `${(r.n / max) * 100}%` }} /></div>
        </li>
      ))}
    </ul>
  );
}

export default function ShowcaseBlock({ initial }: { initial: Showcase }) {
  const [d, setD] = useState(initial);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(async () => {
      setNow(Date.now());
      try {
        const r = await fetch(`${API}/showcase`);
        if (r.ok) setD(await r.json());
      } catch { /* лишаємо попередні дані */ }
    }, 60000);
    return () => clearInterval(t);
  }, []);

  const totalSources = d.sources.media + d.sources.telegram + d.sources.youtube;
  const kinds = Object.entries(d.by_kind_day).sort((a, b) => b[1] - a[1])
    .map(([k, n]) => ({ label: `${KIND[k]?.[0] ?? ""} ${KIND[k]?.[1] ?? k}`, n }));

  return (
    <div className="sc">
      <div className="sc-live" suppressHydrationWarning><i />Наживо · останній матеріал зібрано {ago(d.last_collected_at, now)}</div>
      <div className="sc-tiles">
        <div className="sc-tile">
          <span>Джерел скануємо</span><b>{fmt(totalSources)}</b>
          <small>📰 {fmt(d.sources.media)} ЗМІ · ✈️ {fmt(d.sources.telegram)} Telegram · ▶️ {fmt(d.sources.youtube)} YouTube
            {d.networks.length ? ` · ${d.networks.join(", ")}` : ""}</small>
        </div>
        <div className="sc-tile"><span>Зібрано за добу</span><b>{fmt(d.mentions.day)}</b><small>матеріалів за останні 24 години</small></div>
        <div className="sc-tile"><span>За 30 днів</span><b>{fmt(d.mentions.month)}</b><small>у середньому {fmt(Math.round(d.mentions.month / 30))} на день</small></div>
        <div className="sc-tile"><span>Усього в архіві</span><b>{fmt(d.mentions.total)}</b>
          <small>{d.regions ? `регіональні джерела з ${d.regions} областей` : "пошук до 12 місяців назад"}</small></div>
      </div>

      <div className="sc-row">
        <div className="sc-card sc-wide">
          <h3>Матеріалів щодня, останні 30 днів</h3>
          <Daily data={d.daily} />
        </div>
        <div className="sc-card">
          <h3>За добу за типом джерела</h3>
          <Bars rows={kinds} />
        </div>
      </div>

      <div className="sc-row sc-row-rev">
        <div className="sc-card">
          <h3>Найактивніші джерела за добу</h3>
          <Bars rows={d.top_sources.map((s) => ({ label: `${KIND[s.kind]?.[0] ?? ""} ${s.name}`, n: s.n }))} />
        </div>
        <div className="sc-card sc-wide">
          <h3>Щойно знайдено</h3>
          <ul className="sc-feed">
            {d.latest.map((m) => (
              <li key={m.url}>
                <a href={m.url} target="_blank" rel="noopener nofollow">{m.title}</a>
                <span suppressHydrationWarning>{KIND[m.kind]?.[0]} {m.source} · {ago(m.published_at, now)}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
