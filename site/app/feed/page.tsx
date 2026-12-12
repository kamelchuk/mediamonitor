import Header from "../lib/header";
import Feed from "./feed";

export const metadata = {
  title: "Щойно знайдено — МедіаМонітор",
  description: "Стрічка свіжих матеріалів з українських онлайн-ЗМІ, Telegram і YouTube з фільтрами.",
};

export default function FeedPage() {
  return (
    <>
      <Header active="feed" />
      <main className="wrap" style={{ padding: "36px 24px 72px" }}>
        <Feed />
      </main>
    </>
  );
}
