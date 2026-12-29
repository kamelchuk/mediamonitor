import { load, when } from "./lib";
import Shell from "./shell";
import type { SourceRow } from "./sources/page";

type Overview = {
  stats: { label: string; value: number }[]; plans: { title: string; n: number }[];
  collector_last: string | null; failing: number; worst: SourceRow[];
};

export default async function Admin() {
  const d = await load<Overview>("/overview");
  const minutes = d.collector_last ? Math.floor((Date.now() - Date.parse(d.collector_last)) / 60000) : null;
  const alive = minutes !== null && minutes <= 30;
  return (
    <Shell active="/admin" title="Огляд">
      <p className={alive ? "ad-ok" : "ad-err"}>
        {alive ? "Збір працює" : "Збір не працює"}, останнє опитування джерел: {when(d.collector_last)}
      </p>
      <div className="ad-tiles">
        {d.stats.map((s) => <div className="sc-tile" key={s.label}><span>{s.label}</span><b>{s.value.toLocaleString("uk-UA")}</b></div>)}
      </div>
      <div className="ad-cols">
        <section className="sc-card">
          <h2>Користувачі за тарифами</h2>
          <dl className="ad-dl">{d.plans.map((p) => <div key={p.title}><dt>{p.title}</dt><dd>{p.n}</dd></div>)}</dl>
        </section>
        <section className="sc-card">
          <h2>Джерела з помилками: {d.failing}</h2>
          {d.worst.length === 0 ? <p className="ad-dim">Усі ввімкнені джерела відповідають.</p> : (
            <>
              <ul className="ad-list">{d.worst.map((s) => (
                <li key={s.id}><b>{s.name}</b><span className="ad-dim">{s.errors} помилок поспіль. {s.last_error}</span></li>
              ))}</ul>
              <a href="/admin/sources?status=failing">Усі джерела з помилками</a>
            </>
          )}
        </section>
      </div>
    </Shell>
  );
}
