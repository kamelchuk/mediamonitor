"""Що не індексуємо: оперативні сигнали повітряної тривоги та повідомлення про
рух ракет і БпЛА (короткі пости моніторингових каналів). Новини про наслідки
атак (загиблі, руйнування, заяви посадовців) лишаються.

Очищення вже зібраного: python -m mm.filters purge [--dry-run]
"""
from __future__ import annotations

import re

from mm.text import normalize

MAX_LEN = 170        # сигнал про рух цілей: один-два короткі рядки
MAX_LEN_SIREN = 450  # оголошення/відбій тривоги буває з переліком районів

# підписи каналів («Надіслати новину», «Підписатися») не рахуємо в довжину
_FOOTER = re.compile(
    r"(надіслати новину|підписат\w*( на)?|підпишись|прислать новость|подписат\w*|"
    r"канал, де пишуть).*$|https?://\S+|@\w+", re.IGNORECASE | re.MULTILINE)

# оголошення або відбій повітряної тривоги на початку повідомлення
_SIREN = re.compile(
    r"^.{0,90}?(\bвідбій\b.{0,25}(тривог|загроз|небезпек|балістик)|"
    r"(?<!під час )(?<!додаток «)\bповітрян(а|у) тривог(а|у)\b)", re.IGNORECASE | re.DOTALL)

_TARGET = (r"\b(ракет(а|и|у|ою|ам|ами)?|крилат\w+|бпла|р?бпла|бпл|шахед\w*|шахід\w*|мопед\w*|дрон(и|ів|а)?|"
           r"безпілотник\w*|гербер\w+|каб(и|ів|а|ами)?|кр|циркон\w*|кинджал\w*|калібр\w*|бандерол\w+|"
           r"реактив\w*|швидкісн\w+ ціл\w+|балістик\w*|баліст)\b")
_MOVE = (r"(\bкурс(ом)?\b|напрям\w*|\bрух\w*|\bлет(ить|ять)\b|\b(в|у) бік\b|\bповз\b|\bнад\b|\bна\b|\bпо\b|"
         r"\bчерез\b|\bбіля\b|\bпоблизу\b|\bз\b|➡|→)")
_MOVING = re.compile(_TARGET + r"[^\n]{0,70}?" + _MOVE, re.IGNORECASE)
_THREAT = re.compile(
    r"загроз\w*\s+(застосуванн\w+|ударн\w+|балістик\w*|ракетн\w+|(ворожих )?бпла|кабів|по балістиці)|"
    r"активність ворожої тактичної авіації|"
    r"\b(с?пуск\w*|виліт|зліт)\s+(ракет|балістик|кабів|бпла|міг|ту-|су-)|"
    r"^\W*тривога\b.{0,20}(поширилась|оголошена|триває)|рівень небезпеки через|"
    r"\bбалістика\b\W*(на|з|!|$)|чисте небо|небо чисте",
    re.IGNORECASE)

# ознаки новини: наслідки, заяви, джерела, події на фронті (укр. і рос.)
_NEWS = re.compile(
    r"загину|загибл|поранен|постраждал|травм|зруйнов|руйнуван|пошкодж|жертв|рятувальник|дснс|пожеж|загорян|"
    r"горить|уламк|вибух|влуч|приліт|прилет|поціл|удар(ив|или|ила|у|ом|ами)?\b|атак|уражен|уразил|вразил|знищ|збит|збил|"
    r"знешкодж|заяв|повідом|підтверд|попереди|зеленськ|путін|трамп|генштаб|\bсбу\b|\bгур\b|\bцру\b|уряд|кабмін|"
    r"рада\b|прокуратур|розслідув|перемир|аеродром|\bтрас|рух транспорт|водії|перекрит|збір|донат|"
    r"виробни|розроб|випробу|експерт|reuters|bloomberg|відео|кадри|фото|"
    r"погиб|ранен|обломк|пожар|взрыв|заявил|сообщ|підби(в|ли|то)",
    re.IGNORECASE)


def is_air_alert(title: str, text: str) -> bool:
    body = normalize(text or title).strip()
    if title and not body.startswith(normalize(title).strip()[:40]):
        body = f"{normalize(title).strip()}\n{body}"
    body = _FOOTER.sub("", body).strip()
    if _SIREN.search(body) and len(body) <= MAX_LEN_SIREN:
        return not _NEWS.search(body[:200])
    if len(body) > MAX_LEN or _NEWS.search(body):
        return False
    return bool(_THREAT.search(body) or _MOVING.search(body))


async def purge(dry_run: bool = False) -> int:
    """Прибрати вже зібрані сигнали тривоги з бази й пошукового індексу."""
    from sqlalchemy import delete, select

    from mm import db
    from mm.models import Delivery, Mention, PersonScan, Statement
    from mm.search import LocalBackend, backend

    await db.init_db()
    ids: list[str] = []
    async with db.session() as s:
        last = ""
        while True:  # частинами, щоб не тримати довгу транзакцію
            rows = (await s.execute(select(Mention.id, Mention.title, Mention.snippet)
                                    .where(Mention.id > last).order_by(Mention.id).limit(5000))).all()
            if not rows:
                break
            last = rows[-1][0]
            ids += [i for i, t, sn in rows if is_air_alert(t or "", sn or "")]
    print(f"Знайдено сигналів тривоги/прольотів: {len(ids)}")
    if dry_run or not ids:
        return len(ids)
    b = backend()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        async with db.session() as s:
            for model, col in ((Delivery, Delivery.mention_id), (PersonScan, PersonScan.mention_id),
                               (Statement, Statement.mention_id), (Mention, Mention.id)):
                await s.execute(delete(model).where(col.in_(chunk)))
            await s.commit()
        if isinstance(b, LocalBackend):
            for d in chunk:
                b.docs.pop(d, None)
        else:
            await b.client.delete_by_query(index=b.docs_index, body={"query": {"ids": {"values": chunk}}},
                                           conflicts="proceed", refresh=False)
    print(f"Прибрано: {len(ids)}")
    return len(ids)


def main() -> None:
    import asyncio
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "purge":
        asyncio.run(purge(dry_run="--dry-run" in sys.argv))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
