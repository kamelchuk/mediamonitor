import Header from "../lib/header";
import { apiGet } from "../lib/api";

export const metadata = { title: "Посадовці — МедіаМонітор", description: "Народні депутати, члени уряду й інші посадовці: виступи в Раді, згадки в медіа, помічники." };
export const dynamic = "force-dynamic";

type Row = { id: number; full_name: string; photo: string | null; role: string; faction: string | null };

export default async function Officials({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  const { q = "" } = await searchParams;
  const rows = (await apiGet<Row[]>(`/officials?current=true&limit=500&q=${encodeURIComponent(q)}`, 3600)) ?? [];
  return (
    <>
      <Header active="officials" />
      <main className="wrap" style={{ padding: "36px 24px 72px" }}>
        <h1>Посадовці</h1>
        <p className="muted" style={{ maxWidth: 720 }}>Чинні народні депутати, члени уряду, Президент і керівник ОП. У досьє: посади, виступи в Раді зі стенограм, свіжі згадки в медіа, помічники нардепа. Дані з відкритих даних Верховної Ради та kmu.gov.ua.</p>
        <form className="of-search" action="/officials">
          <input className="fd-input" name="q" defaultValue={q} placeholder="Прізвище або ім'я…" aria-label="Пошук посадовця" />
          <button className="btn btn-primary" type="submit">Знайти</button>
        </form>
        <p className="muted">{rows.length} {q ? "знайдено" : "осіб"}</p>
        <ul className="of-grid">
          {rows.map((r) => (
            <li key={r.id}>
              <a href={`/person/${r.id}`} className="of-card">
                {r.photo ? <img src={r.photo.replace("http://", "https://")} alt="" loading="lazy" /> : <span className="of-ph" aria-hidden>👤</span>}
                <span><b>{r.full_name}</b><small>{r.role}</small>{r.faction && <small>{r.faction}</small>}</span>
              </a>
            </li>
          ))}
        </ul>
      </main>
    </>
  );
}
