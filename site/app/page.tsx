import Demo from "./demo";
import ShowcaseBlock, { type Showcase } from "./showcase";
import TrendsBlock, { type Trends } from "./trends";
import { BOT } from "./lib/bot";

const plans = [
  { name: "Старт", price: "0", items: ["5 тем", "онлайн-ЗМІ", "до 20 сповіщень на день", "архів 7 днів"] },
  { name: "Особистий", price: "149", items: ["10 тем", "ЗМІ + Telegram-канали", "дайджести 9:00 і 18:00", "архів 30 днів"], hl: true },
  { name: "Профі", price: "499", items: ["20 тем", "+ YouTube і X (скоро)", "звіти PDF/XLSX", "архів 1 рік"] },
  { name: "Бізнес", price: "1 490", items: ["50 тем", "порівняння з конкурентами", "API і вебхуки", "10 користувачів"] },
];

export const dynamic = "force-dynamic"; // дані з API під час запиту (кеш: вітрина 1 хв, лічильники 10 хв)

type Stats = { media: number; telegram: number; mentions: number };

async function getShowcase(): Promise<Showcase | null> {
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!base) return null;
  try {
    const r = await fetch(`${base}/showcase`, { next: { revalidate: 60 } });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

async function getTrends(): Promise<Trends | null> {
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!base) return null;
  try {
    const r = await fetch(`${base}/trends`, { next: { revalidate: 300 } });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

async function getStats(): Promise<Stats | null> {
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!base) return null;
  try {
    const r = await fetch(`${base}/stats`, { next: { revalidate: 600 } });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

const fmt = (n?: number) => (typeof n === "number" ? n : 0).toLocaleString("uk-UA");

export default async function Home() {
  const [stats, showcase, trends] = await Promise.all([getStats(), getShowcase(), getTrends()]);
  return (
    <>
      <header className="top">
        <div className="wrap">
          <a className="brand" href="/"><img src="/logo.svg" alt="" />МедіаМонітор</a>
          <nav className="nav">
            <a className="link" href="/feed">Стрічка</a>
            <a className="link" href="/sources">Джерела</a>
            <a className="btn btn-primary" href={BOT}>Відкрити бот</a>
          </nav>
        </div>
      </header>

      <div className="hero">
        <div className="wrap">
          <h1>Знайте, що про вас пишуть. <em>Першими.</em></h1>
          <p className="lead">Згадки про вас, вашу компанію чи конкурентів в українських онлайн-ЗМІ та Telegram-каналах — одразу в Telegram. Шукаємо в усіх відмінках: «Кличко» знайде і «Кличка», і «Кличкові».</p>
          {stats && typeof stats.media === "number" && (
            <div className="counters">
              <div><b>{fmt(stats.media)}</b><span>онлайн-ЗМІ</span></div>
              <div><b>{fmt(stats.telegram)}</b><span>Telegram-каналів</span></div>
              <div><b>{fmt(stats.mentions)}</b><span>матеріалів в архіві</span></div>
              <div><a href="/sources" style={{ color: "var(--yellow)", fontWeight: 600, marginTop: 14 }}>Каталог джерел →</a></div>
            </div>
          )}
          <div className="actions">
            <a className="btn btn-primary" href={BOT}>Почати безкоштовно в Telegram</a>
            <a className="btn btn-ghost" href="#demo">Спробувати пошук</a>
          </div>
        </div>
      </div>

      {trends && Array.isArray(trends.trending) && (trends.hero || trends.trending.length > 0) && (
        <section style={{ paddingBottom: 0 }}>
          <div className="wrap">
            <h2>Тема дня</h2>
            <p className="muted" style={{ marginTop: 0 }}>Про що сьогодні пишуть помітно більше, ніж зазвичай. Оновлюється кожні 20 хвилин.</p>
            <TrendsBlock data={trends} />
          </div>
        </section>
      )}

      {showcase && Array.isArray(showcase.daily) && (
        <section>
          <div className="wrap">
            <h2>Що ми бачимо просто зараз</h2>
            <ShowcaseBlock initial={showcase} />
            <p style={{ marginTop: 16, display: "flex", gap: 24, flexWrap: "wrap" }}>
              <a href="/feed">Дивитися всю стрічку з фільтрами →</a>
              <a href="/sources">Повний каталог джерел →</a>
            </p>
          </div>
        </section>
      )}

      <section>
        <div className="wrap grid">
          <div className="card"><h3>📰 Онлайн-ЗМІ</h3><p>Загальнонаціональні й регіональні сайти: стрічки новин перевіряємо кожні кілька хвилин.</p></div>
          <div className="card"><h3>✈️ Telegram-канали</h3><p>Публічні канали — головне джерело новин в Україні. Те, чого не бачать дешеві боти.</p></div>
          <div className="card"><h3>🇺🇦 Українська мова</h3><p>Відмінки, порядок слів, апострофи, латиниця (Ukrgasbank), мінус-слова й точні фрази.</p></div>
          <div className="card"><h3>⚡ Миттєво або дайджестом</h3><p>Сповіщення одразу після публікації або підбірка двічі на день — як зручно.</p></div>
        </div>
      </section>

      <section id="demo" style={{ background: "#fff" }}>
        <div className="wrap">
          <h2>Спробуйте: що про вас писали</h2>
          <p className="muted">Введіть ім'я, назву компанії чи тему.</p>
          <Demo />
        </div>
      </section>

      <section id="plans">
        <div className="wrap">
          <h2>Тарифи</h2>
          <div className="grid">
            {plans.map((p) => (
              <div key={p.name} className={`card plan${p.hl ? " hl" : ""}`}>
                <h3>{p.name}</h3>
                <div className="price">{p.price} <span className="muted" style={{ fontSize: 16 }}>грн/міс</span></div>
                <ul>{p.items.map((i) => <li key={i}>{i}</li>)}</ul>
              </div>
            ))}
          </div>
          <p className="muted">Агенція / Enterprise — від 4 900 грн: білий лейбл, соцмережі, персональний менеджер. Річна оплата — знижка 20%.</p>
        </div>
      </section>

      <footer>
        <div className="wrap">
          © 2026 МедіаМонітор · mediamonitor.org.ua · Показуємо заголовки й фрагменти з посиланням на першоджерело.
          Редакціям: <a href="mailto:hello@mediamonitor.org.ua">hello@mediamonitor.org.ua</a> ·{" "}
          <a href="/privacy">Політика конфіденційності</a>
        </div>
      </footer>
    </>
  );
}
