import type { MetadataRoute } from "next";
import { apiGet } from "./lib/api";

const SITE = "https://mediamonitor.org.ua";

export const revalidate = 3600;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const pages: MetadataRoute.Sitemap = ["", "/feed", "/officials", "/sources", "/contacts", "/terms", "/privacy"].map((p) => ({ url: `${SITE}${p}` }));
  const officials = (await apiGet<{ id: number }[]>("/officials?limit=500", 86400)) ?? [];
  return pages.concat(officials.map((o) => ({ url: `${SITE}/person/${o.id}` })));
}
