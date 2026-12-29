import { load, when } from "../lib";
import Shell from "../shell";

type Entry = { id: number; who: string; action: string; at: string };

export default async function LogPage() {
  const items = await load<Entry[]>("/log");
  return (
    <Shell active="/admin/log" title="Журнал">
      <p className="ad-dim">Останні 100 дій в адмінці.</p>
      <table className="ad-table">
        <thead><tr><th>Коли</th><th>Хто</th><th>Дія</th></tr></thead>
        <tbody>{items.map((x) => (
          <tr key={x.id}><td data-l="Коли">{when(x.at)}</td><td data-l="Хто">{x.who}</td><td data-l="Дія" className="ad-url">{x.action}</td></tr>
        ))}</tbody>
      </table>
    </Shell>
  );
}
