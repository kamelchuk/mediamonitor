import { logout } from "./actions";

const TABS = [["/admin", "Огляд"], ["/admin/users", "Користувачі"], ["/admin/sources", "Джерела"], ["/admin/log", "Журнал"]];

export default function Shell({ active, title, children }: { active: string; title: string; children: React.ReactNode }) {
  return (
    <>
      <header className="ad-top">
        <div className="wrap">
          <a className="brand" href="/admin"><img src="/logo.svg" alt="" />Адмінка</a>
          <div className="ad-side"><a href="/">На сайт</a><form action={logout}><button>Вийти</button></form></div>
        </div>
        <nav className="wrap ad-tabs">
          {TABS.map(([href, name]) => (
            <a key={href} href={href} className={href === active ? "on" : undefined}
               aria-current={href === active ? "page" : undefined}>{name}</a>
          ))}
        </nav>
      </header>
      <main className="wrap ad-main"><h1>{title}</h1>{children}</main>
    </>
  );
}

export function Pager({ page, total, size, href }: { page: number; total: number; size: number; href: (p: number) => string }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (pages < 2) return null;
  return (
    <p className="ad-pager">
      {page > 1 && <a href={href(page - 1)}>← Назад</a>}
      <span>Сторінка {page} з {pages}</span>
      {page < pages && <a href={href(page + 1)}>Далі →</a>}
    </p>
  );
}
