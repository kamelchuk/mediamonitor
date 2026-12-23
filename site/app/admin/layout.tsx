import type { Metadata } from "next";
import "./admin.css";

export const metadata: Metadata = {
  title: "Адмінка — МедіаМонітор", description: "", robots: { index: false, follow: false },
};
export const dynamic = "force-dynamic";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return children;
}
