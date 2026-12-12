export async function apiGet<T>(path: string, revalidate = 300): Promise<T | null> {
  const base = process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL;
  if (!base) return null;
  try {
    const r = await fetch(`${base}${path}`, { next: { revalidate } });
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null;
  }
}
