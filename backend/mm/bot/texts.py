from mm.plans import KIND_LABELS, PLANS

EMAIL = "hello@mediamonitor.org.ua"
SITE = "https://mediamonitor.org.ua"
LEGAL = (f'<a href="{SITE}/terms">умови користування</a> і '
         f'<a href="{SITE}/privacy">політику конфіденційності</a>')


def num(n: int) -> str:
    return f"{n:,}".replace(",", "\u202f")


def coverage(counts: dict[str, int]) -> str:
    yt = f", <b>{num(counts['youtube'])}</b> YouTube-каналів" if counts.get("youtube") else ""
    return (f"📡 Моніторимо <b>{num(counts.get('media', 0))}</b> онлайн-ЗМІ, "
            f"<b>{num(counts.get('telegram', 0))}</b> Telegram-каналів{yt}, а також Bluesky і Threads.")


def welcome(counts: dict[str, int]) -> str:
    return (
        "👋 Я <b>МедіаМонітор</b>. Стежу, що пишуть про вас, вашу компанію чи будь-яку тему "
        "в українських онлайн-ЗМІ та Telegram-каналах, і надсилаю згадки сюди.\n\n"
        + coverage(counts) + f"\n\nПродовжуючи, ви приймаєте {LEGAL}."
        + "\n\nПочнімо з першої теми: що відстежуємо?"
    )

HELP = (
    "<b>Як писати запит</b>\n"
    "• <code>Кличко</code> — слово в усіх відмінках (Кличка, Кличку…)\n"
    "• <code>Віталій Кличко</code> — обидва слова поруч, у будь-якому порядку\n"
    "• <code>\"Київська міська рада\"</code> — точна фраза\n"
    "• <code>Укргазбанк, Ukrgasbank</code> — кома означає «або»\n"
    "• <code>Шевченко -Тарас -кобзар</code> — мінус-слова відсіюють зайве\n\n"
    "<b>Команди</b>\n"
    "/new — нова тема\n/topics — мої теми\n"
    "/search слова — пошук за день, тиждень, місяць, 3 або 12 місяців\n"
    "/positions — зміна позиції публічних осіб (Профі, Бізнес)\n"
    "/plan — тариф\n/help — ця довідка\n"
    "/delete_me — видалити обліковий запис і всі теми\n\n"
    f"Питання: {EMAIL}. Читайте {LEGAL}."
)

ASK_QUERY = (
    "Напишіть, що відстежувати: ім'я, назву компанії чи тему.\n"
    "Наприклад: <code>Укргазбанк</code> або <code>Віталій Кличко</code>.\n\n"
    "Можна кілька варіантів через кому, мінус-слова через «-». Довідка: /help"
)

ASK_EXCLUDE = (
    "Є слова, з якими матеріал вам <b>не</b> потрібен? Напишіть їх через пробіл "
    "(наприклад: <code>бокс футбол</code>) або натисніть «Пропустити»."
)

MENU_TOPICS = "📋 Мої теми"
MENU_NEW = "➕ Нова тема"
MENU_SEARCH = "🔎 Разовий пошук"
MENU_PLAN = "💳 Тариф"
MENU_HELP = "❓ Довідка"
MENU_ALL = {MENU_TOPICS, MENU_NEW, MENU_SEARCH, MENU_PLAN, MENU_HELP}


def plans_text(current: str) -> str:
    lines = ["<b>Тарифи</b> (грн на місяць)\n"]
    for p in PLANS.values():
        mark = "✅ " if p.code == current else "• "
        src = " + ".join(KIND_LABELS[k] for k in p.kinds)
        lim = f"до {p.daily_notifications} сповіщень/день" if p.daily_notifications else "без ліміту сповіщень"
        price = "0" if p.price_uah == 0 else (f"від {p.price_uah}" if p.code == "agency" else str(p.price_uah))
        lines.append(f"{mark}<b>{p.title}</b> — {price} грн: {p.max_topics} тем, {src}, {lim}, "
                     f"архів {p.archive_days} дн."
                     + (f", зміна позиції: {p.persons} осіб" if p.persons else ""))
    lines.append("\nМодуль «Зміна позиції» окремо: +299 грн за 5 осіб.")
    lines.append("\nОплата карткою (Monobank, LiqPay, WayForPay) з'явиться найближчим часом. "
                 "Щоб перейти на платний тариф уже зараз, напишіть нам: " + EMAIL)
    return "\n".join(lines)
