from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from mm import services
from mm.bot import keyboards as kb
from mm.bot import texts
from mm.bot.cards import short_line
from mm.rada_video import video_links
from mm.morph import suggest_variants
from mm.plans import ALL_KINDS, KIND_LABELS, get_plan, min_plan_for
from mm.query import build_forms, parse

router = Router()


class NewTopic(StatesGroup):
    query = State()
    exclude = State()
    sources = State()
    mode = State()


MAX_QUERY = 300    # як у публічному API: довгі запити дуже важкі для пошуку
MAX_EXCLUDE = 20   # слів-винятків
TOO_LONG = f"Запит задовгий (більше {MAX_QUERY} символів). Скоротіть його або /cancel."


class OneSearch(StatesGroup):
    query = State()
    period = State()


async def _user(obj: Message | CallbackQuery):
    u = obj.from_user
    return await services.get_or_create_user(u.id, u.username, u.first_name)


# ---------- старт і довідка ----------

def decode_start_topic(args: str | None) -> str | None:
    """Посилання з сайту «Стежити за темою»: /start t_<base64url(utf-8)>."""
    import base64
    if not args or not args.startswith("t_"):
        return None
    raw = args[2:]
    try:
        q = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8").strip()
    except Exception:  # noqa: BLE001
        return None
    return q[:200] if q and parse(q).alts else None


@router.message(CommandStart())
async def start(msg: Message, state: FSMContext, command: CommandObject | None = None) -> None:
    user = await _user(msg)
    if command and command.args == "admin" and await _send_admin_link(msg):  # кнопка на сторінці /admin
        return
    wanted = decode_start_topic(command.args if command else None)
    if wanted:
        plan = get_plan(user.plan)
        active = [t for t in await services.list_topics(user.id) if t.active]
        if len(active) >= plan.max_topics:
            await msg.answer(f"На тарифі «{plan.title}» можна до {plan.max_topics} тем. "
                             "Видаліть зайву тему (/topics) або змініть тариф (/plan).",
                             reply_markup=kb.main_menu())
            return
        await state.clear()
        await state.set_state(NewTopic.query)
        # новий користувач із посилання на сайті не бачить вітання, тож умови показуємо тут
        legal = "" if active else f"\n\nПродовжуючи, ви приймаєте {texts.LEGAL}."
        await msg.answer(f"Створюємо тему «{html.escape(wanted)}»." + legal, reply_markup=kb.main_menu(),
                         disable_web_page_preview=True)
        await _take_query(msg, state, wanted)
        return
    topics = await services.list_topics(user.id)
    if topics:
        await msg.answer("З поверненням! Меню внизу.", reply_markup=kb.main_menu())
        return
    await msg.answer(texts.welcome(await services.source_counts()), reply_markup=kb.main_menu(),
                     disable_web_page_preview=True)
    await state.set_state(NewTopic.query)
    await msg.answer(texts.ASK_QUERY)


@router.message(Command("help"))
@router.message(F.text == texts.MENU_HELP)
async def help_(msg: Message) -> None:
    counts = await services.source_counts()
    await msg.answer(texts.coverage(counts) + "\n\n" + texts.HELP, reply_markup=kb.main_menu(),
                     disable_web_page_preview=True)


@router.message(Command("cancel"))
async def cancel(msg: Message, state: FSMContext) -> None:
    await state.clear()
    await msg.answer("Скасовано.", reply_markup=kb.main_menu())


# ---------- майстер теми ----------

@router.message(Command("new"))
@router.message(F.text == texts.MENU_NEW)
async def new_topic(msg: Message, state: FSMContext) -> None:
    user = await _user(msg)
    plan = get_plan(user.plan)
    active = [t for t in await services.list_topics(user.id) if t.active]
    if len(active) >= plan.max_topics:
        await msg.answer(f"На тарифі «{plan.title}» можна до {plan.max_topics} тем. "
                         "Видаліть зайву тему (/topics) або змініть тариф (/plan).")
        return
    await state.clear()
    await state.set_state(NewTopic.query)
    await msg.answer(texts.ASK_QUERY)


def _forms_preview(query: str) -> tuple[str, list[str]]:
    q = parse(query)
    forms = build_forms(q)
    lines = []
    for w, fs in forms.items():
        shown = [f for f in fs if f != w][:8]
        if shown:
            lines.append(f"<b>{html.escape(w)}</b>: {html.escape(', '.join(shown))}")
    variants = []
    for a in q.alts:
        if not a.exact:
            variants += suggest_variants(" ".join(a.words))
    text = "Шукатиму також у формах:\n" + "\n".join(lines) if lines else \
        "Шукатиму точно так, як написано."
    if variants:
        text += "\n\nМожу додати написання латиницею: " + html.escape(", ".join(variants))
    return text, variants


@router.message(NewTopic.query, F.text)
async def got_query(msg: Message, state: FSMContext) -> None:
    query = msg.text.strip()
    if len(query) > MAX_QUERY:
        await msg.answer(TOO_LONG)
        return
    if query.startswith("/") or not parse(query).alts:
        await msg.answer("Не бачу слів для пошуку. Спробуйте ще раз або /cancel.")
        return
    await _take_query(msg, state, query)


async def _take_query(msg: Message, state: FSMContext, query: str) -> None:
    preview, variants = _forms_preview(query)
    await state.update_data(query=query, variants=variants)
    await msg.answer(preview, reply_markup=kb.forms_kb(bool(variants)))


@router.callback_query(NewTopic.query, F.data.startswith("forms:"))
async def forms_cb(cb: CallbackQuery, state: FSMContext) -> None:
    action = cb.data.split(":")[1]
    data = await state.get_data()
    if action == "edit":
        await cb.message.edit_text("Добре, напишіть запит заново.")
    else:
        if action == "addlat" and data.get("variants"):
            await state.update_data(query=data["query"] + ", " + ", ".join(data["variants"]))
        await cb.message.edit_reply_markup(reply_markup=None)
        await state.set_state(NewTopic.exclude)
        await cb.message.answer(texts.ASK_EXCLUDE, reply_markup=kb.skip_kb())
    await cb.answer()


async def _ask_sources(msg: Message, state: FSMContext, user) -> None:
    plan = get_plan(user.plan)
    selected = set(plan.kinds)
    await state.update_data(sources=sorted(selected))
    await state.set_state(NewTopic.sources)
    await msg.answer("Де шукати?", reply_markup=kb.sources_kb(selected, plan.kinds))


@router.message(NewTopic.exclude, F.text)
async def got_exclude(msg: Message, state: FSMContext) -> None:
    words = [w.lstrip("-") for w in msg.text.split() if w.strip("-")][:MAX_EXCLUDE]
    words = [w[:50] for w in words]
    data = await state.get_data()
    if words:
        await state.update_data(query=data["query"] + " " + " ".join(f"-{w}" for w in words))
    await _ask_sources(msg, state, await _user(msg))


@router.callback_query(NewTopic.exclude, F.data == "excl:skip")
async def skip_exclude(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_reply_markup(reply_markup=None)
    await _ask_sources(cb.message, state, await _user(cb))
    await cb.answer()


@router.callback_query(NewTopic.sources, F.data.startswith("src:"))
async def sources_cb(cb: CallbackQuery, state: FSMContext) -> None:
    user = await _user(cb)
    plan = get_plan(user.plan)
    key = cb.data.split(":")[1]
    data = await state.get_data()
    selected = set(data.get("sources", []))
    if key == "locked":
        kind = cb.data.split(":")[2]
        need = min_plan_for(kind)
        await cb.answer(f"{KIND_LABELS[kind]} входить у тарифи від «{need.title}» "
                        f"({need.price_uah} грн). /plan", show_alert=True)
        return
    if key == "done":
        if not selected:
            await cb.answer("Оберіть хоча б одне джерело", show_alert=True)
            return
        await cb.message.edit_reply_markup(reply_markup=None)
        await state.set_state(NewTopic.mode)
        await cb.message.answer("Як надсилати згадки?", reply_markup=kb.mode_kb(plan.digests))
        await cb.answer()
        return
    selected ^= {key}
    await state.update_data(sources=sorted(selected))
    await cb.message.edit_reply_markup(reply_markup=kb.sources_kb(selected, plan.kinds))
    await cb.answer()


@router.callback_query(NewTopic.mode, F.data.startswith("mode:"))
async def mode_cb(cb: CallbackQuery, state: FSMContext) -> None:
    mode = cb.data.split(":")[1]
    if mode == "locked":
        await cb.answer("Дайджести доступні з тарифу «Особистий» (149 грн). /plan", show_alert=True)
        return
    user = await _user(cb)
    data = await state.get_data()
    await state.clear()
    query = data["query"]
    title = ", ".join(" ".join(a.words) for a in parse(query).alts)[:60]
    try:
        topic = await services.create_topic(user, title=title.title(), query=query,
                                            sources=set(data.get("sources", [])), mode=mode)
    except services.LimitError as e:
        await cb.message.edit_text(str(e))
        return
    await cb.message.edit_reply_markup(reply_markup=None)
    found = await services.search_mentions(query, topic.source_kinds, days=7, size=5)
    text = (f"✅ Тему «<b>{html.escape(topic.title)}</b>» створено. "
            + ("Нові згадки надсилатиму одразу." if mode == "instant"
               else "Дайджест — о 9:00 і 18:00."))
    if found:
        videos = await video_links(list(found))
        text += "\n\nОстанні згадки за 7 днів:\n" + "\n".join(short_line(m, s, videos.get(m.id)) for m, s in found)
    else:
        text += "\n\nЗа останні 7 днів згадок не знайшов — повідомлю, щойно з'являться."
    await cb.message.answer(text, disable_web_page_preview=True, reply_markup=kb.main_menu())
    await cb.answer()


# ---------- мої теми ----------

@router.message(Command("topics"))
@router.message(F.text == texts.MENU_TOPICS)
async def my_topics(msg: Message) -> None:
    user = await _user(msg)
    topics = await services.list_topics(user.id)
    plan = get_plan(user.plan)
    if not topics:
        await msg.answer("Тем ще немає. Створіть першу: /new")
        return
    await msg.answer(f"Ваші теми ({len(topics)} з {plan.max_topics}):")
    for t in topics:
        status = "" if t.active else " ⏸"
        src = " + ".join(KIND_LABELS[k] for k in ALL_KINDS if k in t.source_kinds)
        mode = "миттєво" if t.mode == "instant" else "дайджест"
        await msg.answer(f"<b>{html.escape(t.title)}</b>{status}\n<code>{html.escape(t.query)}</code>\n"
                         f"{src} · {mode}", reply_markup=kb.topic_kb(t.id, t.active))


@router.callback_query(F.data.startswith("t:"))
async def topic_cb(cb: CallbackQuery) -> None:
    _, action, tid = cb.data.split(":")
    user = await _user(cb)
    tid = int(tid)
    if action == "cancel":
        await cb.message.delete()
        return await cb.answer()
    topic = await services.get_topic(user.id, tid)
    if topic is None:
        return await cb.answer("Тему не знайдено", show_alert=True)
    if action == "recent":
        await cb.message.answer(f"<b>{html.escape(topic.title)}</b>: за який період?",
                                reply_markup=kb.period_kb(f"t:{tid}", services.allowed_days(user)))
    elif action == "toggle":
        t = await services.update_topic(user, tid, active=not topic.active)
        await cb.message.edit_reply_markup(reply_markup=kb.topic_kb(tid, t.active))
    elif action == "del":
        await cb.message.answer(f"Видалити тему «{html.escape(topic.title)}»?",
                                reply_markup=kb.confirm_del_kb(tid))
    elif action == "delok":
        await services.delete_topic(user, tid)
        await cb.message.edit_text("🗑 Тему видалено.")
    await cb.answer()


# ---------- пошук за період ----------

async def _results_text(title: str, days: int, total: int, found) -> str:
    period = services.PERIODS.get(days, f"{days} дн.")
    head = f"🔎 <b>{html.escape(title)}</b> — за {period}: знайдено {texts.num(total)}"
    if not found:
        return head + "\nЗгадок немає."
    more = f"\n…показано {len(found)} найсвіжіших" if total > len(found) else ""
    videos = await video_links(list(found))
    return head + "\n\n" + "\n".join(short_line(m, s, videos.get(m.id)) for m, s in found) + more


async def _ask_period(msg: Message, state: FSMContext, query: str) -> None:
    user = await _user(msg)
    await state.set_state(OneSearch.period)
    await state.update_data(search_query=query)
    await msg.answer(f"🔎 <b>{html.escape(query)}</b>: за який період?",
                     reply_markup=kb.period_kb("s", services.allowed_days(user)))


@router.message(Command("search"))
async def search_cmd(msg: Message, command: CommandObject, state: FSMContext) -> None:
    if command.args:
        if len(command.args) > MAX_QUERY:
            await msg.answer(TOO_LONG)
            return
        await _ask_period(msg, state, command.args)
    else:
        await state.set_state(OneSearch.query)
        await msg.answer("Що шукаємо?")


@router.message(F.text == texts.MENU_SEARCH)
async def search_menu(msg: Message, state: FSMContext) -> None:
    await state.set_state(OneSearch.query)
    await msg.answer("Що шукаємо? Ім'я, компанія чи тема.")


@router.message(OneSearch.query, F.text)
async def search_text(msg: Message, state: FSMContext) -> None:
    if len(msg.text.strip()) > MAX_QUERY:
        await msg.answer(TOO_LONG)
        return
    await _ask_period(msg, state, msg.text.strip())


@router.callback_query(F.data.startswith("p:"))
async def period_cb(cb: CallbackQuery, state: FSMContext) -> None:
    parts = cb.data.split(":")
    if parts[1] == "lock":
        return await cb.answer("Довший архів — на вищих тарифах: Особистий — 30 днів, "
                               "Профі — 12 місяців. /plan", show_alert=True)
    user = await _user(cb)
    days = min(int(parts[-1]), services.allowed_days(user))
    if parts[1] == "s":
        data = await state.get_data()
        query = data.get("search_query")
        if not query:
            return await cb.answer("Пошук застарів, почніть заново: /search", show_alert=True)
        title = query
        kinds = services.allowed_kinds(user, set(services.ALL_KINDS))
    else:
        topic = await services.get_topic(user.id, int(parts[2]))
        if topic is None:
            return await cb.answer("Тему не знайдено", show_alert=True)
        query, title, kinds = topic.query, topic.title, topic.source_kinds
    await cb.answer("Шукаю…")
    total, found = await services.search_mentions_total(query, kinds, days=days, size=10)
    await cb.message.answer(await _results_text(title, days, total, found), disable_web_page_preview=True)


# ---------- тариф і відгуки ----------

@router.message(Command("plan"))
@router.message(F.text == texts.MENU_PLAN)
async def plan(msg: Message) -> None:
    user = await _user(msg)
    await msg.answer(texts.plans_text(user.plan))


@router.callback_query(F.data.startswith("fb:"))
async def feedback(cb: CallbackQuery) -> None:
    _, val, did = cb.data.split(":")
    await services.record_feedback(int(did), cb.from_user.id, int(val))
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Дякую! Це допоможе краще відбирати згадки." if val == "-1" else "Дякую!")


@router.message(Command("delete_me"))
async def delete_me(msg: Message) -> None:
    await msg.answer("Видалити ваш обліковий запис і всі теми? Це не можна скасувати.",
                     reply_markup=kb.ikb([[("Так, видалити все", "me:del"), ("Скасувати", "me:keep")]]))


@router.callback_query(F.data.startswith("me:"))
async def delete_me_cb(cb: CallbackQuery, state: FSMContext) -> None:
    if cb.data == "me:del":
        await services.delete_user(cb.from_user.id)
        await state.clear()
        await cb.message.edit_text("Ваші дані видалено. Щоб почати знову — /start.")
    else:
        await cb.message.edit_text("Нічого не видалено.")
    await cb.answer()


@router.message(Command("stats"))
async def admin_stats(msg: Message) -> None:
    from mm.config import get_settings
    if not get_settings().is_admin(msg.from_user.id, msg.from_user.username):
        return await fallback(msg)
    st = await services.admin_stats()
    await msg.answer("<b>Статистика</b>\n" + "\n".join(f"{k}: {v}" for k, v in st.items()))


async def _send_admin_link(msg: Message) -> bool:
    """Одноразове посилання в адмінку сайту. False — людина не адмін або це не приватний чат."""
    from mm import admin
    if msg.chat.type != "private" or not admin.is_web_admin(msg.from_user.id):
        return False
    url = await admin.create_login_link(msg.from_user.id)
    await msg.answer(f"Вхід в адмінку: {url}\n\nПосилання одноразове й діє {admin.LOGIN_MINUTES} хв. "
                     "Нікому його не пересилайте.", disable_web_page_preview=True)
    return True


@router.message(Command("admin"))
async def admin_login(msg: Message) -> None:
    if not await _send_admin_link(msg):
        await fallback(msg)


@router.message(F.text)
async def fallback(msg: Message) -> None:
    await msg.answer("Оберіть дію в меню внизу або /help.", reply_markup=kb.main_menu())
