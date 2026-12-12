import Header from "../../lib/header";
import { apiGet } from "../../lib/api";
import { botTopicLink } from "../../lib/bot";
import Assistants from "./assistants";

type Post = { kind: string; title: string; date_begin: string | null; date_end: string | null; convocation: number | null; district: string | null; party: string | null };
type Card = {
  id: number; full_name: string; photo: string | null; anketa_url: string | null; birthday: string | null; aliases?: string[];
  posts: Post[];
  socials?: { platform: string; url: string; confidence: string; sources: string | null }[];
  assistants: { total: number; by_kind: Record<string, number>; items: { full_name: string; kind: string }[]; source: string };
  speeches: { total: number; since: string | null; latest: { id: string; title: string; url: string; published_at: string; video: string | null }[] };
  mentions: { total_30d: number; query: string; latest: { title: string; url: string; source: string; kind: string; published_at: string }[] };
};

export const dynamic = "force-dynamic";
const ICON: Record<string, string> = { media: "📰", telegram: "✈️", youtube: "▶️", bluesky: "🦋", threads: "🧵", rada: "🏛" };
const d = (iso: string | null) => (iso ? new Date(iso.length === 10 ? iso + "T12:00:00" : iso).toLocaleDateString("uk-UA", { day: "numeric", month: "long", year: "numeric" }) : "");
const fmt = (n: number) => n.toLocaleString("uk-UA");

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const c = await apiGet<Card>(`/officials/${Number(id)}`, 600);
  return { title: c ? `${c.full_name} — досьє — МедіаМонітор` : "Досьє — МедіаМонітор" };
}

export default async function Person({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const c = await apiGet<Card>(`/officials/${Number(id)}`, 600);
  if (!c) {
    return (<><Header active="officials" /><main className="wrap" style={{ padding: "48px 24px" }}><h1>Досьє не знайдено</h1><p><a href="/officials">До списку посадовців →</a></p></main></>);
  }
  const current = c.posts.filter((p) => !p.date_end && ["mp", "speaker", "cabinet", "president", "op"].includes(p.kind) && (p.kind !== "mp" || p.convocation === 9));
  const isMp = current.some((p) => p.kind === "mp");
  const groups = c.posts.filter((p) => p.kind === "faction" || p.kind === "committee" || p.kind === "rada");
  const history = c.posts.filter((p) => !groups.includes(p) && !current.includes(p));
  const mp = current.find((p) => p.kind === "mp");
  return (
    <>
      <Header active="officials" />
      <main className="wrap" style={{ padding: "36px 24px 72px" }}>
        <p className="muted" style={{ margin: "0 0 12px" }}><a href="/officials">← Посадовці</a></p>
        <div className="ps-head">
          {c.photo ? <img className="ps-photo" src={c.photo.replace("http://", "https://")} alt={c.full_name} /> : <div className="ps-photo ps-ph" aria-hidden>👤</div>}
          <div>
            <h1 style={{ margin: "0 0 6px" }}>{c.full_name}</h1>
            {c.aliases && c.aliases.length > 0 && <p className="muted" style={{ margin: "0 0 6px" }}>Раніше: {c.aliases.join(", ")}</p>}
            {current.map((p) => <div key={p.title} className="ps-role">{p.title}</div>)}
            {mp?.district && <div className="muted">{mp.district}</div>}
            {mp?.party && <div className="muted">Партія: {mp.party}</div>}
            <div className="ps-actions">
              <a className="btn btn-primary" href={botTopicLink(c.mentions.query)}>🔔 Стежити за згадками в боті</a>
              {c.anketa_url && <a className="btn ps-ghost" href={c.anketa_url} target="_blank" rel="noopener">Анкета на сайті Ради ↗</a>}
            </div>
          </div>
        </div>

        <div className="ps-tiles">
          <div className="sc-tile"><span>Виступів у Раді</span><b>{fmt(c.speeches.total)}</b><small>{c.speeches.since ? `у стенограмах з ${d(c.speeches.since)}` : "у зібраних стенограмах"}</small></div>
          <div className="sc-tile"><span>Згадок у медіа</span><b>{fmt(c.mentions.total_30d)}</b><small>за 30 днів</small></div>
          {isMp && <div className="sc-tile"><span>Помічників</span><b>{fmt(c.assistants.total)}</b><small>за відкритими даними Ради</small></div>}
        </div>

        <div className="ps-cols">
          <div>
            <section className="td-card ps-sec">
              <h3>Останні виступи в Раді</h3>
              {c.speeches.latest.length === 0 && <p className="muted">Виступів у зібраних стенограмах немає.</p>}
              <ul className="ps-list">
                {c.speeches.latest.map((s) => (
                  <li key={s.id}>
                    <a href={s.url} target="_blank" rel="noopener nofollow">{s.title.replace(/^[^:]+:\s*/, "")}</a>
                    <span>🏛 {d(s.published_at)}{s.video && <> · <a href={s.video} target="_blank" rel="noopener nofollow">▶️ відео</a></>}</span>
                  </li>
                ))}
              </ul>
              {c.speeches.total > c.speeches.latest.length && <p><a href={`/feed?q=${encodeURIComponent(c.full_name.split(" ")[0])}&kinds=rada&hours=168`}>Усі виступи у стрічці →</a></p>}
            </section>
            <section className="td-card ps-sec">
              <h3>Згадки в медіа за 30 днів</h3>
              {c.mentions.latest.length === 0 && <p className="muted">Згадок не знайдено.</p>}
              <ul className="ps-list">
                {c.mentions.latest.map((m) => (
                  <li key={m.url}><a href={m.url} target="_blank" rel="noopener nofollow">{m.title}</a><span>{ICON[m.kind] ?? ""} {m.source} · {d(m.published_at)}</span></li>
                ))}
              </ul>
              <p><a href={`/feed?q=${encodeURIComponent(c.mentions.query)}&hours=168`}>Дивитися у стрічці →</a></p>
            </section>
          </div>
          <div>
            {c.socials && c.socials.length > 0 && (
              <section className="td-card ps-sec">
                <h3>Офіційні соцмережі</h3>
                <ul className="ps-plain">
                  {c.socials.map((x) => (
                    <li key={x.url}>
                      <a href={x.url} target="_blank" rel="noopener nofollow">{x.platform}: {x.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</a>
                      <small>{x.confidence === "висока" ? "підтверджено" : "ймовірно, потребує перевірки"}{x.sources ? ` · ${x.sources}` : ""}</small>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {isMp && <Assistants data={c.assistants} />}
            {groups.length > 0 && (
              <section className="td-card ps-sec">
                <h3>Фракція, комітети, посади в Раді</h3>
                <ul className="ps-plain">{groups.map((p) => <li key={p.title}>{p.title}</li>)}</ul>
              </section>
            )}
            {history.length > 0 && (
              <section className="td-card ps-sec">
                <h3>Попередні посади</h3>
                <ul className="ps-plain">
                  {history.map((p) => (
                    <li key={p.title + p.date_begin}>{p.title}<small>{[d(p.date_begin), d(p.date_end)].filter(Boolean).join(" — ")}{p.party ? ` · ${p.party}` : ""}</small></li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        </div>
        <p className="fd-foot">Дані: відкриті дані Верховної Ради (data.rada.gov.ua), kmu.gov.ua, стенограми пленарних засідань. Помічники — щоденний знімок офіційного набору даних.</p>
      </main>
    </>
  );
}
