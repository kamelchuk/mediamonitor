import Catalog, { type Src } from "./catalog";

export const metadata = {
  title: "Каталог джерел — МедіаМонітор",
  description: "Онлайн-ЗМІ, Telegram- і YouTube-канали, які моніторить МедіаМонітор.",
};
export const dynamic = "force-dynamic"; // дані беремо з API під час запиту (кеш 1 год нижче)

async function getSources(): Promise<Src[] | null> {
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!base) return null;
  try {
    const r = await fetch(`${base}/sources`, { next: { revalidate: 3600 } });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

export default async function Sources() {
  const sources = await getSources();
  return (
    <>
      <header className="top">
        <div className="wrap">
          <a className="brand" href="/"><img src="/logo.svg" alt="" />МедіаМонітор</a>
          <nav className="nav">
            <a className="link" href="/feed">Стрічка</a>
            <a className="link" href="/sources">Джерела</a>
            <a className="btn btn-primary" href="https://t.me/mediamonitoruabot">Відкрити бот</a>
          </nav>
        </div>
      </header>
      <main className="wrap" style={{ padding: "40px 24px 72px" }}>
        <h1>Каталог джерел</h1>
        <p className="muted" style={{ maxWidth: 720 }}>
          Ці джерела МедіаМонітор перевіряє постійно, нові матеріали з'являються в пошуку за кілька хвилин.
          Окремо шукаємо згадки по всій мережі Bluesky і Threads. Хочете додати джерело або прибрати своє?
          Напишіть на <a href="mailto:hello@mediamonitor.org.ua">hello@mediamonitor.org.ua</a>.
        </p>
        {sources ? <Catalog sources={sources} /> : <p>Каталог тимчасово недоступний, спробуйте пізніше.</p>}
      </main>
    </>
  );
}
