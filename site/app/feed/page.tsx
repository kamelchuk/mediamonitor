import Feed from "./feed";
import { BOT } from "../lib/bot";

export const metadata = {
  title: "Щойно знайдено — МедіаМонітор",
  description: "Стрічка свіжих матеріалів з українських онлайн-ЗМІ, Telegram і YouTube з фільтрами.",
};

export default function FeedPage() {
  return (
    <>
      <header className="top">
        <div className="wrap">
          <a className="brand" href="/"><img src="/logo.svg" alt="" />МедіаМонітор</a>
          <nav className="nav">
            <a className="link on" href="/feed">Стрічка</a>
            <a className="link" href="/sources">Джерела</a>
            <a className="btn btn-primary" href={BOT}>Відкрити бот</a>
          </nav>
        </div>
      </header>
      <main className="wrap" style={{ padding: "36px 24px 72px" }}>
        <Feed />
      </main>
    </>
  );
}
