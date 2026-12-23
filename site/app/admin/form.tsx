"use client";

import { startTransition, useActionState, useEffect, useRef } from "react";
import type { Result } from "./actions";

/** Форма з дією на сервері: блокує кнопку під час запиту й показує результат поруч.
 *  clear — очистити поля після успіху. */
export default function ActionForm({ action, className, label, tone, clear, children }: {
  action: (prev: Result, form: FormData) => Promise<Result>;
  className?: string; label: string; tone?: "ghost"; clear?: boolean; children?: React.ReactNode;
}) {
  const [result, run, pending] = useActionState(action, null);
  const ref = useRef<HTMLFormElement>(null);
  useEffect(() => { if (clear && result?.ok) ref.current?.reset(); }, [clear, result]);
  // onSubmit замість самого action: інакше React очищає поля навіть після помилки
  return (
    <form ref={ref} action={run} className={className} onSubmit={(e) => {
      e.preventDefault();
      const data = new FormData(e.currentTarget);
      startTransition(() => run(data));
    }}>
      {children}
      <button className={`ad-btn${tone === "ghost" ? " ghost" : ""}`} disabled={pending}>{pending ? "…" : label}</button>
      <span role="status" className={result ? (result.ok ? "ad-ok" : "ad-err") : undefined}>{result?.text}</span>
    </form>
  );
}
