"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { botTopicLink } from "../lib/bot";

const API = process.env.NEXT_PUBLIC_API_URL ?? "https://api.mediamonitor.org.ua";
const KINDS: [string, string, string][] = [
  ["media", "📰", "Онлайн-ЗМІ"], ["telegram", "✈️", "Telegram"], ["youtube", "▶️", "YouTube"],
  ["bluesky", "🦋", "Bluesky"], ["threads", "🧵", "Threads"], ["rada", "🏛", "Стенограми Ради"],
];
const ICON = Object.fromEntries(KINDS.map(([k, i]) => [k, i]));
const PERIODS: [number, string][] = [[1, "1 год"], [6, "6 год"], [24, "доба"], [168, "тиждень"]];
const DEFAULT_KINDS = ["media", "telegram", "youtube", "bluesky", "threads", "rada"];

type Item = { id: string; url: string; title: string; snippet: string; source: string; source_id: number;
  kind: string; region: string | null; official: boolean; published_at: string; dups: number; video?: string | null; official_id?: number | null };
type Resp = { total: number; facets: Record<string, number>; items: Item[]; new: number; next_before: string | null };
type Src = { id: number; name: string; kind: string; region: string | null };
type F = { q: string; hours: number; kinds: string[]; region: string; regional: boolean;
  sourceId: number | null; sourceName: string; collapse: boolean; quotes: boolean };

const fmt = (n: number) => n.toLocaleString("uk-UA");
const INIT: F = { q: "", hours: 24, kinds: DEFAULT_KINDS, region: "", regional: false, sourceId: null,
  sourceName: "", collapse: true, quotes: false };

function fromUrl(): F {
  const p = new URLSearchParams(window.location.search);
  const h = Number(p.get("hours"));
  const k = (p.get("kinds") ?? "").split(",").filter((x) => DEFAULT_KINDS.includes(x));
  return {
    q: p.get("q") ?? "", hours: PERIODS.some(([v]) => v === h) ? h : 24, kinds: k.length ? k : DEFAULT_KINDS,
    region: p.get("region") ?? "", regional: p.get("regional") === "1",
    sourceId: p.get("source") ? Number(p.get("source")) : null, sourceName: p.get("sname") ?? "",
    collapse: p.get("collapse") !== "0", quotes: p.get("quotes") === "1",
  };
}

function toParams(f: F, forUrl: boolean): URLSearchParams {
  const p = new URLSearchParams();
  if (f.q.trim()) p.set("q", f.q.trim());
  if (forUrl ? f.hours !== 24 : true) p.set("hours", String(f.hours));
  if (f.kinds.length !== DEFAULT_KINDS.length) p.set("kinds", f.kinds.join(","));
  if (forUrl) {
    if (f.region) p.set("region", f.region);
    if (f.regional) p.set("regional", "1");
    if (f.sourceId) { p.set("source", String(f.sourceId)); p.set("sname", f.sourceName); }
    if (!f.collapse) p.set("collapse", "0");
    if (f.quotes) p.set("quotes", "1");
  } else {
    const reg = f.region || (f.regional ? "*" : "");
    if (reg) p.set("region", reg);
    if (f.sourceId) p.set("source_id", String(f.sourceId));
    p.set("collapse", String(f.collapse));
    if (f.quotes) p.set("quotes", "true");
  }
  return p;
}

function timeOf(iso: string, now: number): [string, string] {
  const d = new Date(iso);
  const m = Math.max(0, Math.round((now - d.getTime()) / 60000));
  const hm = d.toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
  if (m < 60) return [hm, m < 1 ? "щойно" : `${m} хв`];
  if (m < 24 * 60) return [hm, `${Math.round(m / 60)} год`];
  return [hm, d.toLocaleDateString("uk-UA", { day: "numeric", month: "short" })];
}

function lastAgo(iso: string, now: number): string {
  const m = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000));
  if (m < 1) return "щойно";
  return m < 60 ? `${m} хв тому` : m < 1440 ? `${Math.round(m / 60)} год тому` : `${Math.round(m / 1440)} дн тому`;
}

export default function Feed() {
  const [f, setF] = useState<F>(INIT);
  const [ready, setReady] = useState(false);
  const [qInput, setQInput] = useState("");
  const [data, setData] = useState<Resp | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState(false);
  const [fresh, setFresh] = useState(0);
  const [auto, setAuto] = useState(true);
  const [now, setNow] = useState(() => Date.now());
  const [regions, setRegions] = useState<string[]>([]);
  const [sources, setSources] = useState<Src[] | null>(null);
  const [srcInput, setSrcInput] = useState("");
  const [srcOpen, setSrcOpen] = useState(false);
  const reqId = useRef(0);

  useEffect(() => {
    const u = fromUrl();
    setF(u); setQInput(u.q); setSrcInput(u.sourceName); setReady(true);
    fetch(`${API}/regions`).then((r) => (r.ok ? r.json() : [])).then(setRegions).catch(() => {});
  }, []);

  const load = useCallback(async (filters: F, before?: string) => {
    const id = ++reqId.current;
    setLoading(true); setErr(false);
    const p = toParams(filters, false);
    p.set("limit", "20");
    if (before) p.set("before", before);
    try {
      const r = await fetch(`${API}/feed?${p}`);
      if (!r.ok) throw new Error(String(r.status));
      const d: Resp = await r.json();
      if (id !== reqId.current) return;
      setData(d);
      setItems((prev) => (before ? [...prev, ...d.items.filter((x) => !prev.some((y) => y.id === x.id))] : d.items));
      if (!before) setFresh(0);
      setNow(Date.now());
    } catch {
      if (id === reqId.current) setErr(true);
    } finally {
      if (id === reqId.current) setLoading(false);
    }
  }, []);

  // зміна фільтрів: адреса сторінки + перезавантаження
  useEffect(() => {
    if (!ready) return;
    const qs = toParams(f, true).toString();
    window.history.replaceState(null, "", qs ? `/feed?${qs}` : "/feed");
    load(f);
  }, [f, ready, load]);

  // пошук із затримкою
  useEffect(() => {
    if (!ready) return;
    const t = setTimeout(() => setF((x) => (x.q === qInput ? x : { ...x, q: qInput })), 450);
    return () => clearTimeout(t);
  }, [qInput, ready]);

  // автооновлення: лише лічильник нових
  useEffect(() => {
    if (!auto || !ready) return;
    const t = setInterval(async () => {
      setNow(Date.now());
      const newest = items[0]?.published_at;
      if (!newest || document.hidden) return;
      const p = toParams(f, false);
      p.set("since", newest); p.set("limit", "1");
      try {
        const r = await fetch(`${API}/feed?${p}`);
        if (r.ok) setFresh((await r.json()).new ?? 0);
      } catch { /* спробуємо наступного разу */ }
    }, 60000);
    return () => clearInterval(t);
  }, [auto, ready, f, items]);

  const set = (patch: Partial<F>) => setF((x) => ({ ...x, ...patch }));
  const toggleKind = (k: string) => set({
    kinds: f.kinds.includes(k) ? (f.kinds.length > 1 ? f.kinds.filter((x) => x !== k) : f.kinds) : [...f.kinds, k],
  });
  const reset = () => { setQInput(""); setSrcInput(""); setF(INIT); };

  const srcMatches = useMemo(() => {
    const s = srcInput.trim().toLowerCase();
    if (!sources || s.length < 2) return [];
    return sources.filter((x) => x.name.toLowerCase().includes(s)).slice(0, 8);
  }, [sources, srcInput]);
  const openSources = () => {
    setSrcOpen(true);
    if (!sources) fetch(`${API}/sources`).then((r) => r.json()).then(setSources).catch(() => setSources([]));
  };

  const facets = data?.facets ?? {};
  const shownKinds = KINDS.filter(([k]) => k !== "threads" || (facets[k] ?? 0) > 0);
  const kindLabel = f.kinds.length === DEFAULT_KINDS.length ? null
    : f.kinds.map((k) => KINDS.find((x) => x[0] === k)?.[2]).join(" + ");
  const chips: [string, () => void][] = [];
  if (f.q) chips.push([f.q, () => { setQInput(""); set({ q: "" }); }]);
  if (f.hours !== 24) chips.push([PERIODS.find(([v]) => v === f.hours)![1], () => set({ hours: 24 })]);
  if (kindLabel) chips.push([kindLabel, () => set({ kinds: DEFAULT_KINDS })]);
  if (f.region) chips.push([f.region, () => set({ region: "" })]);
  if (f.regional && !f.region) chips.push(["Регіональні", () => set({ regional: false })]);
  if (f.sourceId) chips.push([f.sourceName, () => { setSrcInput(""); set({ sourceId: null, sourceName: "" }); }]);
  if (f.quotes) chips.push(["З цитатами", () => set({ quotes: false })]);
  const periodName = PERIODS.find(([v]) => v === f.hours)![1];

  return (
    <div>
      <div className="fd-top">
        <div>
          <h1 style={{ margin: 0 }}>Щойно знайдено</h1>
          <div className="sc-live" style={{ margin: "6px 0 0" }} suppressHydrationWarning>
            <i />Наживо{data ? ` · ${fmt(data.total)} матеріалів за ${f.hours === 168 ? "тиждень" : f.hours === 24 ? "добу" : periodName}` : ""}
            {items[0] ? ` · останній ${lastAgo(items[0].published_at, now)}` : ""}
          </div>
        </div>
        <label className="fd-toggle">
          <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
          <span className="fd-sw" aria-hidden />Автооновлення
        </label>
      </div>

      <div className="fd-layout">
        <aside className="fd-side" aria-label="Фільтри">
          <h4>Пошук</h4>
          <input className="fd-input" type="search" value={qInput} placeholder="Ім'я, компанія, тема…"
            onChange={(e) => setQInput(e.target.value)} aria-label="Пошук" />
          <div className="fd-note">Шукаємо в усіх відмінках, можна кілька слів через кому</div>

          <h4>Період</h4>
          <div className="fd-seg" role="radiogroup" aria-label="Період">
            {PERIODS.map(([v, l]) => (
              <button key={v} role="radio" aria-checked={f.hours === v} className={f.hours === v ? "on" : ""}
                onClick={() => set({ hours: v })}>{l}</button>
            ))}
          </div>

          <h4>Тип джерела</h4>
          {shownKinds.map(([k, ic, l]) => (
            <label key={k} className="fd-chk">
              <span><input type="checkbox" checked={f.kinds.includes(k)} onChange={() => toggleKind(k)} /> {ic} {l}</span>
              <span className="fd-cnt">{data ? fmt(facets[k] ?? 0) : ""}</span>
            </label>
          ))}

          <h4>Область</h4>
          <select className="fd-input" value={f.region} onChange={(e) => set({ region: e.target.value })} aria-label="Область">
            <option value="">Усі області</option>
            {regions.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <label className="fd-chk" style={{ marginTop: 6 }}>
            <span><input type="checkbox" checked={f.regional} disabled={!!f.region}
              onChange={(e) => set({ regional: e.target.checked })} /> Лише регіональні джерела</span>
          </label>

          <h4>Джерело</h4>
          <div className="fd-ac">
            <input className="fd-input" value={srcInput} placeholder="Почніть вводити назву…" aria-label="Джерело"
              onFocus={openSources} onBlur={() => setTimeout(() => setSrcOpen(false), 150)}
              onChange={(e) => { setSrcInput(e.target.value); if (!e.target.value) set({ sourceId: null, sourceName: "" }); }} />
            {srcOpen && srcMatches.length > 0 && (
              <ul className="fd-acl">
                {srcMatches.map((s) => (
                  <li key={s.id}><button onMouseDown={() => { setSrcInput(s.name); set({ sourceId: s.id, sourceName: s.name }); setSrcOpen(false); }}>
                    {ICON[s.kind] ?? ""} {s.name}{s.region && s.region !== "національне" ? <small> · {s.region}</small> : null}
                  </button></li>
                ))}
              </ul>
            )}
          </div>

          <h4>Показ</h4>
          <label className="fd-chk"><span><input type="checkbox" checked={f.collapse} onChange={(e) => set({ collapse: e.target.checked })} /> Згортати передруки</span></label>
          <label className="fd-chk"><span><input type="checkbox" checked={f.quotes} onChange={(e) => set({ quotes: e.target.checked })} /> Лише з цитатами</span></label>
          <button className="fd-reset" onClick={reset}>Скинути фільтри</button>
        </aside>

        <div className="fd-main">
          <div className="fd-chips">
            {chips.map(([l, off]) => (
              <button key={l} className="fd-chip" onClick={off} aria-label={`Прибрати фільтр ${l}`}>{l} <b>×</b></button>
            ))}
            {data && <span className="fd-sum">{chips.length ? "· " : ""}знайдено {fmt(data.total)}{f.collapse ? ", передруки згорнуто" : ""}</span>}
            {f.q.trim() && <a className="fd-bell-link" href={botTopicLink(f.q)}>🔔 Стежити за «{f.q.trim()}» у боті</a>}
          </div>
          {fresh > 0 && (
            <button className="fd-newbar" onClick={() => { load(f); window.scrollTo({ top: 0, behavior: "smooth" }); }}>
              ↑ {fmt(fresh)} {fresh === 1 ? "новий матеріал" : fresh < 5 ? "нові матеріали" : "нових матеріалів"}, показати
            </button>
          )}
          <div className="fd-list" aria-busy={loading}>
            {items.map((m) => {
              const [hm, rel] = timeOf(m.published_at, now);
              return (
                <article key={m.id} className="fd-item">
                  <div className="fd-time" suppressHydrationWarning>{hm}<small>{rel}</small></div>
                  <div style={{ minWidth: 0 }}>
                    <a className="fd-title" href={m.url} target="_blank" rel="noopener nofollow">{m.title}</a>
                    {m.snippet && <div className="fd-snip" dangerouslySetInnerHTML={{ __html: m.snippet }} />}
                    <div className="fd-meta">
                      <span>{ICON[m.kind] ?? ""} {m.source}</span>
                      {m.region && <span className="fd-tag">{m.region}</span>}
                      {m.official && <span className="fd-tag">офіційне</span>}
                      {m.official_id && <a className="fd-dup" href={`/person/${m.official_id}`}>👤 Досьє</a>}
                      {m.video && <a className="fd-dup" href={m.video} target="_blank" rel="noopener nofollow">▶️ Дивитися у відео</a>}
                      {m.dups > 0 && <span className="fd-dup">+ ще {fmt(m.dups)} {m.dups === 1 ? "передрук" : m.dups < 5 ? "передруки" : "передруків"}</span>}
                    </div>
                  </div>
                  <a className="fd-ico" href={m.url} target="_blank" rel="noopener nofollow" aria-label="Відкрити першоджерело">↗</a>
                </article>
              );
            })}
            {!loading && !err && items.length === 0 && data && (
              <div className="fd-empty">За цими фільтрами нічого не знайдено. Спробуйте довший період або приберіть частину фільтрів.</div>
            )}
            {err && <div className="fd-empty">Не вдалося завантажити стрічку. <button className="fd-reset" onClick={() => load(f)}>Спробувати ще раз</button></div>}
            {loading && items.length === 0 && <div className="fd-empty">Завантажуємо…</div>}
            {data?.next_before && (
              <button className="fd-more" disabled={loading} onClick={() => load(f, data.next_before!)}>
                {loading ? "Завантажуємо…" : "Показати ще 20"}
              </button>
            )}
          </div>
          <p className="fd-foot">Показуємо заголовки й фрагменти з посиланням на першоджерело. Фільтри зберігаються в адресі сторінки, тож посиланням можна поділитися.</p>
        </div>
      </div>
    </div>
  );
}
