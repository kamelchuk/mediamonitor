"""Що не індексуємо: оперативні сигнали повітряної тривоги та повідомлення про
рух ракет і БпЛА (короткі пости моніторингових каналів). Новини про наслідки
атак (загиблі, руйнування, заяви посадовців) лишаються.

Очищення вже зібраного: python -m mm.filters purge [--dry-run]
"""
from __future__ import annotations

import re

from mm.text import normalize

MAX_LEN = 450  # оперативні сигнали короткі; довгі матеріали — це вже новини

_ALERT = re.compile(
    r"повітрян\w* тривог|відбій\s+(повітряної\s+)?тривог|\bтривога\b|"
    r"загроз\w* (застосування|ударн|балістичн|ракетн|бпла|кабів|каб\b)|"
    r"балістик|баліст\.|"
    r"(ракет\w*|крилат\w*|бпла|бпл\b|шахед\w*|шахід\w*|мопед\w*|дрон\w*|гербер\w*|каб\w*|кр\b)"
    r"[^.!\n]{0,60}(курс\w*|напрям\w*|рух\w*|летит\w*|летят\w*|в бік|у бік|в районі|у районі|на \w+|над \w+|повз)|"
    r"(курсом|у напрямку|в напрямку)\s+(на\s+)?\w+|"
    r"пуск\w* (ракет|кабів|каб\b|бпла)|"
    r"(зліт|злетів|злетіли|вильот\w*)\s+(міг|ту-|су-|бортів|стратег)|"
    r"монітор\w* (повітрян|неба)|"
    r"група бпла|групи бпла|нова група|чисте небо|небо чисте",
    re.IGNORECASE)

_NEWS = re.compile(
    r"загину|загибл|поранен|постраждал|зруйнов|пошкодж|жертв|рятувальник|дснс|"
    r"пожеж|збито|збили|знешкодж|заявив|заявила|повідомив|повідомила|зеленськ|"
    r"уряд|кабмін|верховна рада|прокуратур|розслідув",
    re.IGNORECASE)


def is_air_alert(title: str, text: str) -> bool:
    body = normalize(f"{title}\n{text}").strip()
    if len(normalize(text or title).strip()) > MAX_LEN:
        return False
    if not _ALERT.search(body):
        return False
    return not _NEWS.search(body)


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
