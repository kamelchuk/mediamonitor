"use server";

import { revalidatePath } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { call, COOKIE } from "./lib";

export type Result = { ok: boolean; text: string } | null;

// Next.js сам перевіряє, що Origin дії збігається з доменом сайту (захист від CSRF);
// права перевіряє API за сесією в кожному запиті.

async function send(path: string, body: unknown, done: string): Promise<Result> {
  let r: Response;
  try {
    r = await call(path, body);
  } catch {
    return { ok: false, text: "Сервер не відповідає, спробуйте ще раз" };
  }
  if (r.status === 401) redirect("/admin/login");
  if (!r.ok) {
    const detail = (await r.json().catch(() => null))?.detail;
    return { ok: false, text: typeof detail === "string" ? detail : "Перевірте введені дані" };
  }
  revalidatePath("/admin", "layout");
  return { ok: true, text: done };
}

export async function login(_: Result, form: FormData): Promise<Result> {
  let r: Response;
  try {
    r = await call("/login", { token: String(form.get("token") ?? "") });
  } catch {
    return { ok: false, text: "Сервер не відповідає, спробуйте ще раз" };
  }
  if (!r.ok) return { ok: false, text: "Посилання недійсне або вже використане. Візьміть у боті нове." };
  const { session, max_age } = await r.json();
  (await cookies()).set(COOKIE, session, { httpOnly: true, secure: true, sameSite: "lax", path: "/", maxAge: max_age });
  redirect("/admin");
}

export async function logout(): Promise<void> {
  await call("/logout", {}).catch(() => null);
  (await cookies()).set(COOKIE, "", { httpOnly: true, secure: true, sameSite: "lax", path: "/", maxAge: 0 });
  redirect("/admin/login");
}

export async function changePlan(_: Result, form: FormData): Promise<Result> {
  const days = Number(form.get("days"));
  return send(`/users/${Number(form.get("id"))}/plan`,
    { plan: String(form.get("plan")), days: days > 0 ? days : null }, "Збережено");
}

export async function toggleSource(_: Result, form: FormData): Promise<Result> {
  const active = form.get("active") === "1";
  return send(`/sources/${Number(form.get("id"))}/active`, { active }, active ? "Увімкнено" : "Вимкнено");
}

export async function addSource(_: Result, form: FormData): Promise<Result> {
  const body = { kind: form.get("kind"), url: String(form.get("url") ?? ""), name: String(form.get("name") ?? "") };
  return send("/sources", body, "Джерело додано, збір почнеться за кілька хвилин");
}
