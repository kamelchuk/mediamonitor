"use client";

export default function AdminError({ reset }: { reset: () => void }) {
  return (
    <main className="wrap ad-main">
      <h1>Дані не завантажилися</h1>
      <p>API не відповідає або повернуло помилку. Перевірте, чи працює сервіс, і спробуйте ще раз.</p>
      <button className="ad-btn" onClick={reset}>Спробувати ще раз</button>
    </main>
  );
}
