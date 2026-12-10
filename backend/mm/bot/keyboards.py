from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
                           ReplyKeyboardMarkup)

from mm.bot import texts


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=texts.MENU_TOPICS), KeyboardButton(text=texts.MENU_NEW)],
        [KeyboardButton(text=texts.MENU_SEARCH), KeyboardButton(text=texts.MENU_PLAN),
         KeyboardButton(text=texts.MENU_HELP)],
    ])


def ikb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows])


def forms_kb(has_variants: bool) -> InlineKeyboardMarkup:
    rows = [[("✅ Так, підходить", "forms:ok"), ("✏️ Змінити", "forms:edit")]]
    if has_variants:
        rows.insert(0, [("➕ Додати латиницю", "forms:addlat")])
    return ikb(rows)


def skip_kb() -> InlineKeyboardMarkup:
    return ikb([[("Пропустити", "excl:skip")]])


def sources_kb(selected: set[str], allowed: tuple[str, ...]) -> InlineKeyboardMarkup:
    from mm.plans import ALL_KINDS, KIND_LABELS

    def box(k: str) -> tuple[str, str]:
        if k not in allowed:
            return ("🔒 " + KIND_LABELS[k], f"src:locked:{k}")
        return (("✅ " if k in selected else "☐ ") + KIND_LABELS[k], f"src:{k}")
    btns = [box(k) for k in ALL_KINDS]
    return ikb([btns[:2], btns[2:], [("Далі →", "src:done")]])


def mode_kb(digests_allowed: bool) -> InlineKeyboardMarkup:
    dig = ("🗞 Дайджест 9:00 і 18:00", "mode:digest") if digests_allowed else \
        ("🔒 Дайджест (від 149 грн)", "mode:locked")
    return ikb([[("⚡ Миттєво", "mode:instant")], [dig]])


def topic_kb(topic_id: int, active: bool) -> InlineKeyboardMarkup:
    return ikb([
        [("🔎 Згадки за період", f"t:recent:{topic_id}")],
        [("⏸ Пауза" if active else "▶️ Увімкнути", f"t:toggle:{topic_id}"),
         ("🗑 Видалити", f"t:del:{topic_id}")],
    ])


def confirm_del_kb(topic_id: int) -> InlineKeyboardMarkup:
    return ikb([[("Так, видалити", f"t:delok:{topic_id}"), ("Скасувати", "t:cancel:0")]])


def feedback_kb(delivery_id: int) -> InlineKeyboardMarkup:
    return ikb([[("👍", f"fb:1:{delivery_id}"), ("👎 Не те", f"fb:-1:{delivery_id}")]])


def period_kb(prefix: str, allowed_days: int) -> InlineKeyboardMarkup:
    """prefix: 's' (разовий пошук) або 't:<id>' (тема)."""
    from mm.services import PERIODS
    buttons = []
    for days, label in PERIODS.items():
        if days <= allowed_days:
            buttons.append((label.capitalize(), f"p:{prefix}:{days}"))
        else:
            buttons.append(("🔒 " + label, "p:lock:0"))
    return ikb([buttons[:3], buttons[3:]])
