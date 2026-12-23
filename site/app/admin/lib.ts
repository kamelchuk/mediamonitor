import { cookies } from "next/headers";
import { redirect } from "next/navigation";

// __Host-: браузер приймає cookie лише через HTTPS і лише для цього домену, без піддоменів
export const COOKIE = "__Host-mm_admin";

/** Запит до API адмінки. Токен сесії живе в HttpOnly-cookie й до браузерного коду не потрапляє. */
export async function call(path: string, body?: unknown): Promise<Response> {
  const token = (await cookies()).get(COOKIE)?.value ?? "";
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  return fetch(`${base}/admin${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
}

/** Дані для сторінки; без дійсної сесії — на сторінку входу. */
export async function load<T>(path: string): Promise<T> {
  if (!(await cookies()).has(COOKIE)) redirect("/admin/login");
  const r = await call(path);
  if (r.status === 401) redirect("/admin/login");
  if (!r.ok) throw new Error(`API ${r.status}`);
  return r.json();
}

export function when(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("uk-UA", {
    timeZone: "Europe/Kyiv", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

export function day(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString("uk-UA", { timeZone: "Europe/Kyiv" }) : "";
}

export type Search = Promise<Record<string, string | string[] | undefined>>;

/** Параметр адреси як рядок. */
export function param(p: Record<string, string | string[] | undefined>, key: string): string {
  const v = p[key];
  return typeof v === "string" ? v : "";
}
