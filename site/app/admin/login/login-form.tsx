"use client";

import { useEffect, useState } from "react";
import { login } from "../actions";
import ActionForm from "../form";

/** Токен приходить після «#» і йде на сервер лише за кнопкою: попередній перегляд посилання його не витратить. */
export default function LoginForm({ bot }: { bot: string }) {
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => {
    const read = () => setToken(location.hash.slice(1));
    read();
    addEventListener("hashchange", read);
    return () => removeEventListener("hashchange", read);
  }, []);
  if (token === null) return null;
  return (
    <>
      {token
        ? <ActionForm action={login} className="ad-login-form" label="Увійти"><input type="hidden" name="token" value={token} /></ActionForm>
        : <p>Вхід без пароля: бот надсилає одноразове посилання. Його отримує лише власник сервісу.</p>}
      <p><a className={token ? undefined : "ad-btn"} href={bot}>{token ? "Отримати нове посилання в боті" : "Отримати посилання в боті"}</a></p>
      {!token && <p className="ad-dim">Або надішліть боту команду /admin.</p>}
    </>
  );
}
