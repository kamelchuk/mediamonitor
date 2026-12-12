import { BOT } from "./bot";

export default function Header({ active }: { active?: "feed" | "sources" | "officials" }) {
  return (
    <header className="top">
      <div className="wrap">
        <a className="brand" href="/"><img src="/logo.svg" alt="" />МедіаМонітор</a>
        <nav className="nav">
          <a className={`link${active === "feed" ? " on" : ""}`} href="/feed">Стрічка</a>
          <a className={`link${active === "officials" ? " on" : ""}`} href="/officials">Посадовці</a>
          <a className={`link${active === "sources" ? " on" : ""}`} href="/sources">Джерела</a>
          <a className="btn btn-primary" href={BOT}>Відкрити бот</a>
        </nav>
      </div>
    </header>
  );
}
