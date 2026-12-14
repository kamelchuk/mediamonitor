import Header from "./lib/header";

export const metadata = { title: "Сторінку не знайдено — МедіаМонітор" };

export default function NotFound() {
  return (
    <>
      <Header />
      <main className="wrap" style={{ padding: "48px 24px" }}>
        <h1>Сторінку не знайдено</h1>
        <p><a href="/">На головну →</a> · <a href="/officials">Посадовці →</a></p>
      </main>
    </>
  );
}
