"""Бот: «Зміна позиції» — /positions, додавання осіб, сповіщення."""
from __future__ import annotations

import html

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from mm import services
from mm.bot import texts
from mm.bot.cards import fmt_dt
from mm.bot.keyboards import ikb
from mm.models import Mention, Source, Statement
from mm.plans import get_plan
from mm.positions import service as pos

router = Router()

STANCE = {-2: "різко проти", -1: "радше проти", 0: "нейтрально", 1: "радше за", 2: "рішуче за"}
VERDICT_TITLE = {"position_change": "Можлива зміна позиції", "contradiction": "Можлива суперечність"}
DISCLAIMER = "Оцінку зроблено автоматично і вона може помилятися. Перевірте першоджерела."


class AddPerson(StatesGroup):
    name = State()


async def _user(obj: Message | CallbackQuery):
    u = obj.from_user
    return await services.get_or_create_user(u.id, u.username, u.first_name)


def _q(text: str, limit: int = 300) -> str:
    text = text.strip()
    return html.escape(text if len(text) <= limit else text[:limit].rstrip() + "…")


def statement_line(st: Statement, m: Mention, src: Source) -> str:
    kind = "цитата" if st.direct else "переказ"
    return (f"• <b>{html.escape(st.theme)}</b> ({STANCE.get(st.stance, '')}), {fmt_dt(st.said_at)}\n"
            f"  «{_q(st.quote, 200)}» ({kind}, "
            f'<a href="{html.escape(m.url)}">{html.escape(src.name)}</a>)')


def alert_card(a: pos.AlertView) -> str:
    title = VERDICT_TITLE.get(a.alert.verdict, VERDICT_TITLE["position_change"])
    parts = [f"⚖️ <b>{title}</b>",
             f"👤 {html.escape(a.person.name)} · тема: {html.escape(a.new.theme)}", "",
             f"<b>Раніше</b>, {fmt_dt(a.old.said_at)}, "
             f'<a href="{html.escape(a.old_m.url)}">{html.escape(a.old_src.name)}</a>:',
             f"«{_q(a.old.quote)}»", "",
             f"<b>Тепер</b>, {fmt_dt(a.new.said_at)}, "
             f'<a href="{html.escape(a.new_m.url)}">{html.escape(a.new_src.name)}</a>:',
             f"«{_q(a.new.quote)}»"]
    if a.alert.explanation:
        parts += ["", f"<i>{html.escape(a.alert.explanation)}</i>"]
    if a.alert.after_event:
        parts.append(f"Між заявами: {html.escape(a.alert.after_event)}")
    parts += ["", f"<i>{DISCLAIMER}</i>"]
    return "\n".join(parts)


def alert_kb(delivery_id: int):
    return ikb([[("👍 Влучно", f"pfb:1:{delivery_id}"), ("👎 Помилка", f"pfb:-1:{delivery_id}")]])


async def _list(msg: Message, user) -> None:
    plan = get_plan(user.plan)
    persons = await pos.list_watched(user.id)
    if plan.persons <= 0:
        await msg.answer("⚖️ <b>Зміна позиції</b>\nБот стежить за заявами публічних осіб і повідомляє, "
                         "коли позиція з якогось питання помітно змінилась або заяви суперечать одна "
                         "одній.\n\nДоступно з тарифу «Профі» (2 особи) і «Бізнес» (10 осіб). /plan")
        return
    rows = [[(f"👤 {p.name}", f"pos:view:{p.id}")] for p in persons]
    if len(persons) < plan.persons:
        rows.append([("➕ Додати особу", "pos:add:0")])
    head = (f"⚖️ <b>Зміна позиції</b>: {len(persons)} з {plan.persons} осіб.\n"
            "Стежу лише за публічними особами: політиками, посадовцями, лідерами організацій.")
    if not persons:
        head += "\n\nДодайте першу особу кнопкою нижче."
    await msg.answer(head, reply_markup=ikb(rows))


@router.message(Command("positions"))
async def positions_cmd(msg: Message, state: FSMContext) -> None:
    await state.clear()
    await _list(msg, await _user(msg))


@router.message(AddPerson.name, F.text)
async def add_person_name(msg: Message, state: FSMContext) -> None:
    if msg.text.startswith("/") or msg.text in texts.MENU_ALL:
        await state.clear()
        await msg.answer("Додавання особи скасовано. Натисніть потрібну кнопку ще раз.")
        return
    user = await _user(msg)
    try:
        p = await pos.add_watch(user, msg.text)
    except pos.PositionsError as e:
        await msg.answer(str(e))
        return
    await state.clear()
    note = ("Аналізую згадки за останні 3 місяці, щоб було з чим порівнювати нові заяви. "
            "Перші результати з'являться тут за кілька годин." if not p.backfill_done else
            "Ця особа вже в системі, заяви вже зібрано.")
    await msg.answer(f"✅ Стежу за заявами: <b>{html.escape(p.name)}</b>.\n{note}\n\n"
                     "Коли знайду можливу зміну позиції, надішлю обидві цитати з посиланнями.",
                     reply_markup=ikb([[("👤 Відкрити", f"pos:view:{p.id}")]]))


@router.callback_query(F.data.startswith("pos:"))
async def positions_cb(cb: CallbackQuery, state: FSMContext) -> None:
    _, action, pid = cb.data.split(":")
    user = await _user(cb)
    pid = int(pid)
    if action == "add":
        await state.set_state(AddPerson.name)
        await cb.message.answer("Напишіть ім'я і прізвище публічної особи, наприклад: Віталій Кличко")
        return await cb.answer()
    if action == "list":
        await _list(cb.message, user)
        return await cb.answer()
    person = await pos.get_watched(user.id, pid)
    if person is None:
        return await cb.answer("Особу не знайдено", show_alert=True)
    if action == "view":
        sts = await pos.recent_statements(pid, 5)
        alerts = await pos.recent_alerts(pid, 3)
        total = await pos.count_statements(pid)
        lines = [f"👤 <b>{html.escape(person.name)}</b>: зібрано заяв {total}."]
        if person.public is False and not total:
            lines.append("Схоже, це не публічна особа, тому заяви не аналізуються.")
        elif not person.backfill_done:
            lines.append("Ще аналізую архів, зазирніть пізніше.")
        if alerts:
            lines += ["", "<b>Можливі зміни позиції:</b>"]
            for a in alerts:
                lines.append(f"• {html.escape(a.new.theme)}: {fmt_dt(a.old.said_at)} → "
                             f"{fmt_dt(a.new.said_at)}. {html.escape(a.alert.explanation)}")
        if sts:
            lines += ["", "<b>Останні заяви:</b>"] + [statement_line(*r) for r in sts]
        await cb.message.answer("\n".join(lines), disable_web_page_preview=True,
                                reply_markup=ikb([[("🗑 Не стежити", f"pos:del:{pid}"),
                                                   ("← Список", "pos:list:0")]]))
    elif action == "del":
        await pos.remove_watch(user.id, pid)
        await cb.message.edit_text(f"Більше не стежу за заявами: {html.escape(person.name)}.")
    await cb.answer()


@router.callback_query(F.data.startswith("pfb:"))
async def alert_feedback(cb: CallbackQuery) -> None:
    _, val, did = cb.data.split(":")
    await pos.record_feedback(int(did), cb.from_user.id, int(val))
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.answer("Дякую! Це допоможе точніше розпізнавати зміни позиції.")


async def send_alerts(bot: Bot) -> int:
    """Надіслати нові сповіщення про зміну позиції (викликає notifier)."""
    from mm.bot.notifier import _send
    sent = 0
    for a in await pos.pending_deliveries():
        try:
            ok = await _send(bot, a.tg_id, alert_card(a), reply_markup=alert_kb(a.delivery_id))
        except TelegramForbiddenError:
            ok = True  # користувач заблокував бота — не пробуємо знову
        if ok:
            await pos.mark_delivered(a.delivery_id)
            sent += 1
    return sent
