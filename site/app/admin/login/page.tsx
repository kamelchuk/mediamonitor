import { BOT } from "../../lib/bot";
import LoginForm from "./login-form";

export default function Login() {
  return (
    <main className="ad-login">
      <div className="sc-card">
        <img src="/logo.svg" alt="" width={40} height={40} />
        <h1>Вхід в адмінку</h1>
        <LoginForm bot={`${BOT}?start=admin`} />
      </div>
    </main>
  );
}
