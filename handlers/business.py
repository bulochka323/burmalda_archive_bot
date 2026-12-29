import asyncio
import html
import logging
import os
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


async def target():
    return int(await db.get_setting("archive_chat", config.OWNER_ID))


async def notify(bot: Bot, title, row, body):
    who = html.escape(row["sender_name"] or "?")
    if row["username"]:
        who += f" (@{html.escape(row['username'])})"
    when = datetime.fromtimestamp(row["date"]).strftime("%d.%m.%Y %H:%M")
    try:
        await call(bot.send_message, await target(),
                   f"<b>{title}</b>\n{who}\nНадіслано: {when}\n\n{body}", parse_mode="HTML")
    except TelegramAPIError as e:
        log.error("Не вдалося надіслати лог: %s", e)


async def send_media(bot: Bot, row):
    kind, chat = row["media_type"], await target()
    sources = [row["file_id"]] if row["file_id"] else []
    if row["file_path"] and os.path.exists(row["file_path"]):
        sources.append(FSInputFile(row["file_path"]))
    for source in sources:
        try:
            await call(getattr(bot, f"send_{kind}"), chat, source)
            return
        except TelegramAPIError as e:
            # Bot API не гарантує, що кожен file_id можна надіслати повторно
            log.warning("Медіа %s/%s недоступне: %s", row["chat_id"], row["message_id"], e)


async def owner_of(bot: Bot, connection_id):
    row = await db.one("SELECT user_id FROM connections WHERE id=?", connection_id)
    if row:
        owner = row[0]
    else:  # подію підключення могли пропустити
        try:
            bc = await bot.get_business_connection(connection_id)
        except TelegramAPIError as e:
            log.error("get_business_connection: %s", e)
            return None
        await save_connection(bc)
        owner = bc.user.id
    return owner if owner == config.OWNER_ID else None


async def save_connection(bc: BusinessConnection):
    rights = getattr(bc, "rights", None)  # Bot API 9.0+
    can_reply = rights.can_reply if rights else getattr(bc, "can_reply", False)
    await db.run("""INSERT INTO connections VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
        can_reply=excluded.can_reply, enabled=excluded.enabled, updated=excluded.updated""",
        bc.id, bc.user.id, bool(can_reply), bc.is_enabled, int(time.time()))


@router.business_connection()
async def on_connection(bc: BusinessConnection):
    if bc.user.id != config.OWNER_ID:
        log.warning("Чуже підключення проігноровано: %s", bc.user.id)
        return
    await save_connection(bc)
    log.info("Business-підключення: enabled=%s", bc.is_enabled)


async def store(bot: Bot, m: Message, owner):
    user = m.from_user
    kind, file_id = media_of(m)
    path = None
    if file_id and config.CACHE_MEDIA:
        try:
            os.makedirs(config.MEDIA_DIR, exist_ok=True)
            path = os.path.join(config.MEDIA_DIR, f"{m.chat.id}_{m.message_id}_{kind}")
            await bot.download(file_id, destination=path)  # хмарний Bot API: до 20 МБ
        except Exception as e:
            log.warning("Кешування не вдалося: %s", e)
            path = None
    await db.run("""INSERT OR IGNORE INTO messages(owner_id,connection_id,chat_id,chat_name,message_id,sender_id,
        sender_name,username,text,media_type,file_id,file_path,date,is_outgoing) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        owner, m.business_connection_id, m.chat.id, m.chat.full_name, m.message_id,
        user.id if user else None, user.full_name if user else m.chat.full_name,
        user.username if user else None, m.text or m.caption or "", kind, file_id, path,
        int(m.date.timestamp()), bool(user and user.id == owner))


async def allowed(chat_id):
    return await db.get_setting("logging", "1") == "1" and not await db.is_ignored(chat_id)


@router.business_message()
async def on_message(m: Message, bot: Bot):
    owner = await owner_of(bot, m.business_connection_id)
    if not owner or not await allowed(m.chat.id):
        return
    await store(bot, m, owner)
    # Відповідь власника на медіа: надсилаємо копію лише того, що вже легально є в архіві.
    # Одноразові (view once / TTL) медіа не перехоплюються: це обхід волі відправника.
    reply = m.reply_to_message
    if reply and m.from_user and m.from_user.id == owner and not reply.has_protected_content:
        row = await db.get_message(owner, m.chat.id, reply.message_id)
        if row and row["file_id"] and row["media_type"] in ("photo", "video", "voice", "video_note"):
            await notify(bot, "Збережене медіа", row, html.escape(row["text"][:1500]))
            await send_media(bot, row)


@router.edited_business_message()
async def on_edit(m: Message, bot: Bot):
    owner = await owner_of(bot, m.business_connection_id)
    if not owner or not await allowed(m.chat.id):
        return
    old = await db.get_message(owner, m.chat.id, m.message_id)
    if not old:
        await store(bot, m, owner)
        return
    new_text = m.text or m.caption or ""
    kind, file_id = media_of(m)
    if new_text == old["text"] and file_id == old["file_id"]:
        return
    await db.run("INSERT INTO edits(msg,old_text,new_text,old_file_id,date) VALUES(?,?,?,?,?)",
                 old["id"], old["text"], new_text, old["file_id"], int(time.time()))
    await db.run("UPDATE messages SET text=?, media_type=?, file_id=?, file_path=?, edited=1 WHERE id=?",
                 new_text, kind, file_id, old["file_path"] if file_id == old["file_id"] else None, old["id"])
    await notify(bot, "Повідомлення змінено", old,
                 f"<b>Було:</b> {html.escape(old['text'][:1500]) or '—'}\n\n"
                 f"<b>Стало:</b> {html.escape(new_text[:1500]) or '—'}\n\n"
                 f"Змінено: {datetime.now():%d.%m.%Y %H:%M}")
    if file_id != old["file_id"]:
        await send_media(bot, old)


@router.deleted_business_messages()
async def on_delete(event: BusinessMessagesDeleted, bot: Bot):
    owner = await owner_of(bot, event.business_connection_id)
    if not owner or not await allowed(event.chat.id):
        return
    for message_id in event.message_ids:
        row = await db.get_message(owner, event.chat.id, message_id)
        if not row or row["deleted"]:
            continue
        await db.run("UPDATE messages SET deleted=1 WHERE id=?", row["id"])
        await notify(bot, "Повідомлення видалено", row, html.escape(row["text"][:3000]) or "[медіа]")
        if row["media_type"]:
            await send_media(bot, row)
