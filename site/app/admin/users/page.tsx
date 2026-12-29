import { changePlan } from "../actions";
import ActionForm from "../form";
import { day, load, param, type Search } from "../lib";
import Shell, { Pager } from "../shell";

type Users = {
  total: number; page: number; page_size: number; plans: { code: string; title: string }[];
  items: {
    id: number; tg_id: number; username: string | null; first_name: string | null; plan: string; plan_title: string;
    plan_until: string | null; expired: boolean; blocked: boolean; admin: boolean; topics: number; created_at: string;
  }[];
};

export default async function UsersPage({ searchParams }: { searchParams: Search }) {
  const p = await searchParams;
  const q = param(p, "q").slice(0, 100);
  const page = Math.max(1, Math.trunc(Number(param(p, "page"))) || 1);
  const d = await load<Users>(`/users?${new URLSearchParams({ q, page: String(page) })}`);
  return (
    <Shell active="/admin/users" title="Користувачі">
      <form className="ad-search">
        <input name="q" type="search" defaultValue={q} placeholder="Ім'я, username або Telegram ID" aria-label="Пошук користувача" />
        <button className="ad-btn">Знайти</button>
      </form>
      <p className="ad-dim">Знайдено: {d.total}</p>
      {d.items.length > 0 && <table className="ad-table">
        <thead><tr><th>Користувач</th><th>З нами з</th><th>Тем</th><th>Тариф</th><th>Змінити тариф</th></tr></thead>
        <tbody>{d.items.map((u) => (
          <tr key={u.id}>
            <td data-l="Користувач">
              <b>{u.first_name || "Без імені"}</b>{" "}
              {u.username && <a href={`https://t.me/${u.username}`}>@{u.username}</a>}
              <div className="ad-dim">ID {u.tg_id}{u.blocked && ", заблокував бота"}</div>
            </td>
            <td data-l="З нами з">{day(u.created_at)}</td>
            <td data-l="Тем">{u.topics}</td>
            <td data-l="Тариф">
              {u.plan_title}
              {u.plan_until && <div className={u.expired ? "ad-err" : "ad-dim"}>{u.expired ? "термін минув" : "до"} {day(u.plan_until)}</div>}
            </td>
            <td data-l="Змінити тариф">
              {u.admin ? <span className="ad-dim">Адміністратор</span> : (
                <ActionForm action={changePlan} className="ad-inline" label="Зберегти">
                  <input type="hidden" name="id" value={u.id} />
                  <select name="plan" defaultValue={u.plan} aria-label="Тариф">
                    {d.plans.map((x) => <option key={x.code} value={x.code}>{x.title}</option>)}
                  </select>
                  <select name="days" defaultValue="30" aria-label="Термін">
                    <option value="30">30 днів</option><option value="90">90 днів</option>
                    <option value="365">рік</option><option value="0">без терміну</option>
                  </select>
                </ActionForm>
              )}
            </td>
          </tr>
        ))}</tbody>
      </table>}
      <Pager page={page} total={d.total} size={d.page_size} href={(n) => `?${new URLSearchParams({ q, page: String(n) })}`} />
    </Shell>
  );
}
