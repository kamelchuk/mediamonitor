import Header from "../lib/header";
import { BOT } from "../lib/bot";
import { EMAIL, OWNER } from "../lib/owner";

export const metadata = { title: "Контакти — МедіаМонітор", description: "Власник сайту МедіаМонітор і контакти." };

export default function Contacts() {
  return (
    <>
      <Header />
      <main className="wrap legal">
        <h1>Контакти</h1>

        <h2>Власник сайту</h2>
        <p>{OWNER.fullName}<br />Код ЄДРПОУ: {OWNER.edrpou}</p>

        <h2>Зв'язок</h2>
        <ul>
          <li>Електронна пошта: <a href={`mailto:${EMAIL}`}>{EMAIL}</a></li>
          <li>Telegram-бот сервісу: <a href={BOT}>@mediamonitoruabot</a></li>
        </ul>

        <h2>Редакціям і авторам</h2>
        <p>Щоб додати своє джерело, прибрати його або окремий матеріал з індексу, напишіть на <a href={`mailto:${EMAIL}`}>{EMAIL}</a> і вкажіть посилання.</p>

        <h2>Персональні дані</h2>
        <p>Запити про доступ до своїх даних, їх виправлення чи видалення надсилайте на ту саму адресу. Подробиці — у <a href="/privacy">Політиці конфіденційності</a>.</p>
      </main>
    </>
  );
}
