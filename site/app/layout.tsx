import type { Metadata } from "next";
import { Inter, Manrope } from "next/font/google";
import Footer from "./lib/footer";
import "./globals.css";

const manrope = Manrope({ subsets: ["latin", "cyrillic"], variable: "--font-head", weight: ["600", "800"] });
const inter = Inter({ subsets: ["latin", "cyrillic"], variable: "--font-body" });

export const metadata: Metadata = {
  title: "МедіаМонітор — згадки в ЗМІ та Telegram",
  description: "Знайте, що про вас пишуть. Першими. Моніторинг українських онлайн-ЗМІ та Telegram-каналів з урахуванням відмінків.",
  metadataBase: new URL("https://mediamonitor.org.ua"),
  openGraph: { locale: "uk_UA", siteName: "МедіаМонітор" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="uk" className={`${manrope.variable} ${inter.variable}`}>
      <body>
        <div className="page">{children}</div>
        <Footer />
      </body>
    </html>
  );
}
