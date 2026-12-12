from mm.filters import is_air_alert

ALERTS = [
    "🔴 Повітряна тривога в Києві та області. Прямуйте до укриття!",
    "🟢 Відбій тривоги",
    "Загроза застосування балістичного озброєння!",
    "БпЛА курсом на Чернігів",
    "Шахеди в районі Білої Церкви, рухаються на північ",
    "Група БпЛА з Чорного моря в напрямку Одеси",
    "Ракета на Дніпро!",
    "Зліт МіГ-31К, загроза по всій території",
    "Пуски КАБів на Харківщину",
]
NEWS = [
    "Унаслідок атаки шахедів на Одесу загинули двоє людей, ще п'ятеро поранені",
    "Зеленський заявив, що Україні потрібні ще системи ППО",
    "Сили ППО збили 45 з 60 дронів, повідомили в Повітряних силах",
    "Кабмін ухвалив зміни до порядку бронювання працівників",
    "Повітряна тривога: як працюватимуть школи Києва. " + "Докладно про нові правила. " * 30,
]


def test_alerts_filtered():
    for t in ALERTS:
        assert is_air_alert("", t), t


def test_news_kept():
    for t in NEWS:
        assert not is_air_alert("", t), t


def test_real_news_about_attacks_is_kept():
    """Короткі новини, які перший варіант фільтра помилково відкидав (з живих даних)."""
    for text in (
        "❗ У Сумах русня ударила дроном по локомотиву електрички. Потяг стояв на пероні",
        "Посольство США у Києві перейшло на дистанційну роботу на тлі інформації про загрозу ракетного удару",
        "🚁 ЦРУ попередило Європу про те, що росія готує свою «Павутину» з дронами на кораблях",
        "Кабінет міністрів виділив гроші на ремонт доріг",
        "Повністю засипало снігом трасу поблизу Кривого Рогу в напрямку Кропивницького, — місцеві ЗМІ",
        "💥 Українські десантники завдали удару по російських «Градах» на Гуляйпільському напрямку",
    ):
        assert not is_air_alert("", text), text


def test_live_signals_are_dropped():
    for text in (
        "🛵 Ударний БпЛА на Суми зі сходу",
        "🚀 \"Бандероль\" повз Липову Долину на Сумщині курсом на Срібне",
        "4х Циркони курсом на Бориспіль ㅤ Надіслати новину @novosti_kieva_bot 👉 ПІДПИСАТИСЯ",
        "🟡 Павлоградський район — повітряна тривога, жовтий рівень 🇺🇦 ПТРК – Підпишись",
        "🟢 Криворізький район — відбій повітряної тривоги",
        "‼️ Київ — спуск балістики!",
        "☄️ Загроза застосування балістичного озброєння з півночі!",
    ):
        assert is_air_alert("", text), text


from mm.filters import junk_kind  # noqa: E402


def test_junk_pages():
    junk = {
        "https://euromaidanpress.com/tags/sanctions-evasion/": "listing",
        "https://ukrfootball.ua/tag/kubok-ukrayini/": "listing",
        "https://glavred.net/rubric/chm-2015": "listing",
        "https://hromadske.ua/ru/authors/diana-podzihun": "listing",
        "https://slovopravdy.com.ua/category/temy/viyna/": "listing",
        "https://lux.fm/ru/music/antitila_artist72": "lux",
        "https://www.0352.ua/estate/323846": "0352",
    }
    for url, kind in junk.items():
        assert junk_kind(url) == kind, url


def test_articles_are_not_junk():
    for url in [
        "https://kolo.news/category/vlada/49794",
        "https://vchysia.media/topic/yak-pratsiuye-systema-otsiniuvannia-360-dosvid-pedahohiv",
        "https://www.0352.ua/news/4012345",
        "https://lux.fm/ru/novosti-ukrainy-i-mira-segodnya_n123",
        "https://www.pravda.com.ua/news/2026/12/11/7500000/",
        "https://t.me/kyivoda/12345",
        "",
    ]:
        assert junk_kind(url) is None, url
