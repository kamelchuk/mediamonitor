import { EMAIL, OWNER } from "./owner";

export default function Footer() {
  return (
    <footer>
      <div className="wrap">
        <p>© 2026 МедіаМонітор · Власник сайту: {OWNER.name}, код ЄДРПОУ {OWNER.edrpou}</p>
        <p>Показуємо заголовки й фрагменти з посиланням на першоджерело. Редакціям: <a href={`mailto:${EMAIL}`}>{EMAIL}</a></p>
        <nav className="foot-nav" aria-label="Правова інформація">
          <a href="/contacts">Контакти</a>
          <a href="/terms">Умови користування</a>
          <a href="/privacy">Політика конфіденційності</a>
        </nav>
      </div>
    </footer>
  );
}
