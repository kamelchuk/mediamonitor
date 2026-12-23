import { addSource, toggleSource } from "../actions";
import ActionForm from "../form";
import { load, param, when, type Search } from "../lib";
import Shell, { Pager } from "../shell";

export type SourceRow = {
  id: number; kind: string; name: string; url: string; region: string | null; active: boolean; errors: number;
  last_error: string | null; last_ok: string | null; last_checked: string | null; manual: boolean;
};
type Sources = { total: number; page_size: number; counts: Record<string, number>; items: SourceRow[] };

const KINDS: Record<string, string> = { media: "ЗМІ", telegram: "Telegram", youtube: "YouTube" };
const TABS = [["all", "Усі"], ["active", "Увімкнені"], ["off", "Вимкнені"], ["failing", "З помилками"]];

export default async function SourcesPage({ searchParams }: { searchParams: Search }) {
  const p = await searchParams;
  const q = param(p, "q").slice(0, 100);
  const status = TABS.some(([k]) => k === param(p, "status")) ? param(p, "status") : "all";
  const page = Math.max(1, Math.trunc(Number(param(p, "page"))) || 1);
  const link = (o: object) => `?${new URLSearchParams({ q, status, page: "1", ...o })}`;
  const d = await load<Sources>(`/sources${link({ page: String(page) })}`);
  return (
    <Shell active="/admin/sources" title="Джерела">
      <details className="sc-card ad-add">
        <summary>Додати джерело</summary>
        <ActionForm action={addSource} className="ad-inline" label="Додати" clear>
          <select name="kind" aria-label="Тип джерела">
            <option value="rss">RSS-стрічка</option><option value="sitemap">News sitemap</option>
            <option value="telegram">Telegram-канал</option><option value="youtube">YouTube-канал</option>
          </select>
          <input name="name" required maxLength={200} placeholder="Назва" aria-label="Назва" />
          <input name="url" required maxLength={500} placeholder="Адреса стрічки, @канал або ID каналу UC…" aria-label="Адреса" className="wide" />
        </ActionForm>
      </details>
      <nav className="ad-filter" aria-label="Стан джерел">
        {TABS.map(([k, name]) => <a key={k} href={link({ status: k })} className={k === status ? "on" : undefined}>{name} {d.counts[k]}</a>)}
      </nav>
      <form className="ad-search">
        <input type="hidden" name="status" value={status} />
        <input name="q" type="search" defaultValue={q} placeholder="Назва або адреса" aria-label="Пошук джерела" />
        <button className="ad-btn">Знайти</button>
      </form>
      <p className="ad-dim">Знайдено: {d.total}</p>
      {d.items.length > 0 && <table className="ad-table">
        <thead><tr><th>Джерело</th><th>Тип</th><th>Востаннє відповіло</th><th>Стан</th><th></th></tr></thead>
        <tbody>{d.items.map((s) => (
          <tr key={s.id}>
            <td data-l="Джерело"><b>{s.name}</b><div className="ad-dim ad-url">{s.url}</div></td>
            <td data-l="Тип">{KINDS[s.kind] ?? s.kind}</td>
            <td data-l="Востаннє відповіло">{when(s.last_ok)}</td>
            <td data-l="Стан">
              {s.active ? "Увімкнено" : "Вимкнено"}
              {s.errors > 0 && <div className="ad-err ad-url">{s.errors} помилок поспіль. {s.last_error}</div>}
            </td>
            <td>
              <ActionForm action={toggleSource} className="ad-inline" tone="ghost" label={s.active ? "Вимкнути" : "Увімкнути"}>
                <input type="hidden" name="id" value={s.id} />
                <input type="hidden" name="active" value={s.active ? "0" : "1"} />
              </ActionForm>
            </td>
          </tr>
        ))}</tbody>
      </table>}
      <Pager page={page} total={d.total} size={d.page_size} href={(n) => link({ page: String(n) })} />
    </Shell>
  );
}
