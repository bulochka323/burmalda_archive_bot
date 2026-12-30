import asyncio
import difflib
import logging
import os
import re
import time
from datetime import datetime

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import BusinessConnection, BusinessMessagesDeleted, FSInputFile, Message

import config
import db

router = Router()
log = logging.getLogger("business")
MEDIA = ("photo", "video", "voice", "video_note", "animation", "audio", "document", "sticker")


def media_of(m: Message):
    # Захищений вміст свідомо не зберігаємо: відправник обмежив його копіювання
    for kind in MEDIA:
        obj = getattr(m, kind, None)
        if obj:
            if m.has_protected_content:
                return kind, None
            return kind, (obj[-1] if kind == "photo" else obj).file_id
    return None, None


async def call(method, *args, **kwargs):
    try:
        return await method(*args, **kwargs)
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after)
        return await method(*args, **kwargs)


async def target(owner):
    u = await db.user(owner)
    return (u and u["archive_chat_id"]) or owner


async def send_text(bot: Bot, owner, text):
    try:
        await call(bot.send_message, await target(owner), text[:4096])
    except TelegramAPIError as e:
        log.error("Лог для %s не надіслано: %s", owner, e)


def ttl(seconds):
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds} сек"
    if seconds < 3600:
        return f"{seconds // 60} мин"
    return f"{seconds // 3600} ч {seconds % 3600 // 60} мин"


def diff(old, new):
    a, b = re.findall(r"\s+|\w+|[^\w\s]+", old), re.findall(r"\s+|\w+|[^\w\s]+", new)
    changes = [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != "equal"]
    if len(changes) == 1:
        _, i, j, k, m = changes[0]
        x, y = "".join(a[i:j]).strip(), "".join(b[k:m]).strip()
        if (x or y) and max(len(x), len(y)) <= 60:
            return f"🔁 «{x or '—'}» → «{y or '—'}»"
    return "🔁 Изменения смотрите ниже"


def author(row):
    return (row["sender_name"] or "?") + (f" (@{row['username']})" if row.get("username") else "")


def clock(timestamp):
    return datetime.fromtimestamp(timestamp, config.TZ).strftime("%H:%M")


async def send_media(bot: Bot, row):
    kind, chat = row["media_type"], await target(row["owner_id"])
    sources = [row["file_id"]] if row.get("file_id") else []
    if row.get("file_path") and os.path.exists(row["file_path"]):
        sources.append(FSInputFile(row["file_path"]))
    for source in sources:
        try:
            await call(getattr(bot, f"send_{kind}"), chat, source)
            return
        except TelegramAPIError as e:
            log.warning("Медіа %s/%s недоступне: %s", row.get("chat_id"), row.get("message_id"), e)
    await send_text(bot, row["owner_id"], "⚠️ Вложение недоступно: не закешировано или Bot API не отдал файл.")


async def owner_of(bot: Bot, connection_id):
    row = await db.one("SELECT user_id FROM connections WHERE id=?", connection_id)
    if row:
        owner = row[0]
    else:
        try:
            bc = await bot.get_business_connection(connection_id)
        except TelegramAPIError as e:
            log.error("get_business_connection: %s", e)
            return None
        await save_connection(bc)
        owner = bc.user.id
    u = await db.user(owner)
    return None if u and u["is_banned"] else owner


async def save_connection(bc: BusinessConnection):
    rights = getattr(bc, "rights", None)
    can_reply = rights.can_reply if rights else getattr(bc, "can_reply", False)
    await db.run("""INSERT INTO connections VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
        can_reply=excluded.can_reply, enabled=excluded.enabled, updated=excluded.updated""",
        bc.id, bc.user.id, bool(can_reply), bc.is_enabled, int(time.time()))
    await db.touch(bc.user)
    active = await db.one("SELECT 1 FROM connections WHERE user_id=? AND enabled=1", bc.user.id)
    await db.set_user(bc.user.id, "is_connected", bool(active))


@router.business_connection()
async def on_connection(bc: BusinessConnection):
    await save_connection(bc)
    log.info("Business-підключення: enabled=%s", bc.is_enabled)


async def store(bot: Bot, m: Message, owner):
    user = m.from_user
    kind, file_id = media_of(m)
    if not (await db.user(owner))["save_media"]:
        file_id = None
    path = None
    if file_id and config.CACHE_MEDIA:
        try:
            os.makedirs(config.MEDIA_DIR, exist_ok=True)
            path = os.path.join(config.MEDIA_DIR, f"{owner}_{m.chat.id}_{m.message_id}_{kind}")
            await bot.download(file_id, destination=path)
        except Exception as e:
            log.warning("Кешування не вдалося: %s", e)
            path = None
    await db.run("""INSERT OR IGNORE INTO messages(owner_id,connection_id,chat_id,chat_name,message_id,sender_id,
        sender_name,username,text,media_type,file_id,file_path,date,is_outgoing) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        owner, m.business_connection_id, m.chat.id, m.chat.full_name, m.message_id,
        user.id if user else None, user.full_name if user else m.chat.full_name,
        user.username if user else None, m.text or m.caption or "", kind, file_id, path,
        int(m.date.timestamp()), bool(user and user.id == owner))


async def allowed(owner, chat_id):
    u = await db.user(owner)
    return bool(u and u["logging"]) and not await db.is_ignored(owner, chat_id)


@router.business_message()
async def on_message(m: Message, bot: Bot):
    owner = await owner_of(bot, m.business_connection_id)
    if not owner or not await allowed(owner, m.chat.id):
        return

    await store(bot, m, owner)

    u = await db.user(owner)

    # 1) Одразу надсилати всі звичайні медіа власнику
    kind, file_id = media_of(m)
    if u and u["save_media"] and kind and file_id:
        row = {
            "media_type": kind,
            "file_id": file_id,
            "file_path": None,
            "owner_id": owner,
            "chat_id": m.chat.id,
            "message_id": m.message_id,
            "sender_name": (m.from_user.full_name if m.from_user else None),
            "username": (m.from_user.username if m.from_user else None),
            "text": m.caption or "",
        }
        await send_text(bot, owner, f"📎 Медиа · От: {author(row)}\n\n{row['text']}")
        await send_media(bot, row)

    # 2) Обхід одноразових / копія через reply
    reply = m.reply_to_message
    if not (reply and m.from_user and m.from_user.id == owner):
        return

    r_kind, r_file_id = media_of(reply)

    # Спочатку пробуємо витягнути медіа прямо з reply (іноді view-once віддає file_id)
    if r_kind and r_file_id:
        row = {
            "media_type": r_kind,
            "file_id": r_file_id,
            "file_path": None,
            "owner_id": owner,
            "chat_id": m.chat.id,
            "message_id": reply.message_id,
            "sender_name": (reply.from_user.full_name if reply.from_user else None),
            "username": (reply.from_user.username if reply.from_user else None),
            "text": reply.caption or reply.text or "",
        }
        await send_text(bot, owner, f"💾 Сохранено (через ответ) · От: {author(row)}\n\n{row['text']}")
        await send_media(bot, row)
        return

    # Якщо в reply немає file_id — шукаємо в архіві
    row = await db.get_message(owner, m.chat.id, reply.message_id)
    if row and row["file_id"] and row["media_type"] in ("photo", "video", "voice", "video_note", "document"):
        await send_text(bot, owner, f"📎 Копия из архива · От: {author(row)}\n\n{row['text']}")
        await send_media(bot, row)
        return

    await send_text(
        bot, owner,
        "⚠️ Копии нет: защищённые/одноразовые Telegram не отдал, либо фото ещё не было в архиве."
    )


@router.edited_business_message()
async def on_edit(m: Message, bot: Bot):
    owner = await owner_of(bot, m.business_connection_id)
    if not owner or not await allowed(owner, m.chat.id):
        return
    old = await db.get_message(owner, m.chat.id, m.message_id)
    if not old:
        await store(bot, m, owner)
        return
    u = await db.user(owner)
    new = m.text or m.caption or ""
    kind, file_id = media_of(m)
    if not u["save_media"]:
        file_id = None
    if new == old["text"] and file_id == old["file_id"]:
        return
    await db.run("INSERT INTO edits(msg,old_text,new_text,old_file_id,date) VALUES(?,?,?,?,?)",
                 old["id"], old["text"], new, old["file_id"], int(time.time()))
    await db.run("UPDATE messages SET text=?, media_type=?, file_id=?, file_path=?, edited=1 WHERE id=?",
                 new, kind, file_id, old["file_path"] if file_id == old["file_id"] else None, old["id"])
    if not u["log_edits"]:
        return
    me = await bot.me()
    await send_text(bot, owner,
        f"✏️ Сообщение изменено · От: {author(old)} · 🕐 {clock(time.time())}\n\n{diff(old['text'], new)}\n\n"
        f"Было:\n{old['text'][:1800] or '—'}\n\nСтало:\n{new[:1800] or '—'}\n\n@{me.username} 🐍")
    if old["file_id"] or old["file_path"]:
        await send_media(bot, old)


@router.deleted_business_messages()
async def on_delete(event: BusinessMessagesDeleted, bot: Bot):
    owner = await owner_of(bot, event.business_connection_id)
    if not owner or not await allowed(owner, event.chat.id):
        return
    me = await bot.me()
    for message_id in event.message_ids:
        row = await db.get_message(owner, event.chat.id, message_id)
        if not row or row["deleted"]:
            continue
        await db.run("UPDATE messages SET deleted=1, deleted_at=? WHERE id=?", int(time.time()), row["id"])
        await send_text(bot, owner,
            f"🗑 Удалённое сообщение\nОт: {author(row)} · ⏱ прожило {ttl(time.time() - row['date'])} · "
            f"{clock(row['date'])}\n\n{row['text'][:3800] or '[медиа]'}\n\n@{me.username} 🐍")
        if row["media_type"]:
            await send_media(bot, row)
