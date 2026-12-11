"use client";
import { useState } from "react";
import { botTopicLink } from "./lib/bot";

export type Trend = { key: string; label: string; n: number; base: number; growth: number | null;
  new: boolean; spark: number[]; kind: string };
export type Popular = { key: string; label: string; n: number; kind: string };
export type Trends = {
  trending: Trend[];
  hero: (Trend & { headlines: { title: string; url: string; source: string; kind: string; published_at: string }[] }) | null;
  popular: Record<string, Popular[]>;
};

const ICON: Record<string, string> = { media: "📰", telegram: "✈️", youtube: "▶️", bluesky: "🦋", threads: "🧵", rada: "🏛" };
const fmt = (n: number) => n.toLocaleString("uk-UA");
const x = (g: number) => "×" + g.toLocaleString("uk-UA", { maximumFractionDigits: 1 });
const DAYS = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];

function ago(iso: string): string {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (m < 60) return m < 1 ? "щойно" : `${m} хв тому`;
  return `${Math.round(m / 60)} год тому`;
}

function sparkLabels(len: number): string[] {
  const out: string[] = [];
  for (let i = len - 1; i >= 1; i--) {
    const d = new Date(Date.now() - i * 86400000);
    out.push(`${DAYS[d.getDay()]} ${d.getDate()}`);
  }
  out.push("останні 24 год");
  return out;
}

function Spark({ vals, w, h, dark, label }: { vals: number[]; w: number; h: number; dark?: boolean; label: string }) {
  const [hov, setHov] = useState<number | null>(null);
  const m = Math.max(1, ...vals);
  const bw = w / vals.length;
  const names = sparkLabels(vals.length);
  return (
    <span className="td-spark" onMouseLeave={() => setHov(null)}>
      <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img"
        aria-label={`${label}: ${vals.map((v, i) => `${names[i]} ${v}`).join(", ")}`}>
        {vals.map((v, i) => {
          const bh = Math.max(2, (v / m) * (h - 2));
          const last = i === vals.length - 1;
          const fill = last ? (dark ? "#FFC928" : "#1F6FEB") : hov === i ? (dark ? "#5B6F8F" : "#8FB0EE") : (dark ? "#33445E" : "#C9D8F5");
          return (
            <g key={i} onMouseEnter={() => setHov(i)}>
              <rect x={i * bw} y={0} width={bw} height={h} fill="transparent" />
              <rect x={i * bw + bw * 0.18} y={h - bh} width={bw * 0.64} height={bh} rx={1.5} fill={fill} />
            </g>
          );
        })}
      </svg>
      {hov !== null && (
        <span className="td-tip" style={{ left: `${((hov + 0.5) / vals.length) * 100}%` }}>
          <b>{fmt(vals[hov])}</b> {names[hov]}
        </span>
      )}
    </span>
  );
}

const PERIODS: [string, string][] = [["1", "доба"], ["7", "тиждень"], ["30", "місяць"]];

export default function TrendsBlock({ data }: { data: Trends }) {
  const [tab, setTab] = useState<"rise" | "top">("rise");
  const [per, setPer] = useState("7");
  const hero = data.hero;
  const pop = data.popular[per] ?? [];
  const popMax = Math.max(1, ...pop.map((p) => p.n));
  return (
    <div className="td-grid">
      {hero ? (
        <div className="td-hero">
          <div className="td-kicker">🔥 Найбільше зростання за добу</div>
          <div className="td-term">{hero.label}</div>
          <span className="td-growth">
            {hero.growth ? `${x(hero.growth)} до звичайного · ` : "нова тема · "}{fmt(hero.n)} матеріалів
          </span>
          <div className="td-meta">Зазвичай ~{fmt(Math.round(hero.base))} на день · {hero.kind}</div>
          <div className="td-big"><Spark vals={hero.spark} w={400} h={70} dark label={hero.label} /></div>
          <ul className="td-heads">
            {hero.headlines.map((h) => (
              <li key={h.url}>
                <a href={h.url} target="_blank" rel="noopener nofollow">{h.title}</a>
                <span suppressHydrationWarning>{ICON[h.kind] ?? ""} {h.source} · {ago(h.published_at)}</span>
              </li>
            ))}
          </ul>
          <a className="btn btn-primary td-btn" href={botTopicLink(hero.label)}>Стежити за темою в боті →</a>
        </div>
      ) : (
        <div className="td-hero"><div className="td-kicker">Тема дня</div>
          <div className="td-meta">Збираємо статистику. Перші тренди з'являться після кількох днів спостережень.</div></div>
      )}
      <div className="td-card">
        <div className="td-tabs" role="tablist">
          <button role="tab" aria-selected={tab === "rise"} className={tab === "rise" ? "on" : ""} onClick={() => setTab("rise")}>Що зростає зараз</button>
          <button role="tab" aria-selected={tab === "top"} className={tab === "top" ? "on" : ""} onClick={() => setTab("top")}>Найпопулярніші теми</button>
        </div>
        {tab === "rise" ? (
          <>
            <p className="td-hint">Матеріалів за 24 години, у скільки разів більше за звичайний день тижня, і динаміка 7 днів</p>
            <table className="td-table">
              <thead className="sr-only"><tr><th>№</th><th>Тема</th><th>Матеріалів за добу</th><th>Зростання</th><th>Динаміка</th></tr></thead>
              <tbody>
                {data.trending.map((r, i) => (
                  <tr key={r.key}>
                    <td className="td-rank">{i + 1}</td>
                    <td><a className="td-name" href={`/feed?q=${encodeURIComponent(r.label)}`}>{r.label}</a>
                      <span className="td-tag">{r.kind}</span>{r.new && <span className="td-new">НОВЕ</span>}</td>
                    <td className="td-num">{fmt(r.n)}</td>
                    <td className="td-x">{r.growth ? x(r.growth) : "—"}</td>
                    <td className="td-sp"><Spark vals={r.spark} w={110} h={26} label={r.label} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="td-foot"><span><i className="td-sw" /> останні 24 години</span><span>Слова й імена враховано в усіх відмінках</span></div>
          </>
        ) : (
          <>
            <div className="td-per">
              {PERIODS.map(([k, l]) => (
                <button key={k} className={per === k ? "on" : ""} onClick={() => setPer(k)}>{l}</button>
              ))}
            </div>
            <ul className="td-pop">
              {pop.map((p, i) => (
                <li key={p.key} title={`${p.label}: ${fmt(p.n)} матеріалів`}>
                  <span className="td-rank">{i + 1}</span>
                  <a className="td-name" href={`/feed?q=${encodeURIComponent(p.label)}&hours=${Math.min(168, Number(per) * 24)}`}>{p.label}</a>
                  <span className="td-tag">{p.kind}</span>
                  <span className="td-poptrack"><i style={{ width: `${(p.n / popMax) * 100}%` }} /></span>
                  <b className="td-num">{fmt(p.n)}</b>
                </li>
              ))}
              {!pop.length && <li className="td-hint">Даних за цей період ще немає.</li>}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}
