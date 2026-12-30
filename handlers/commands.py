import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

import config
import db

router = Router()
router.message.filter(F.chat.type == "private")
log = logging.getLogger("commands")
admin = F.from_user.id.in_(config.ADMIN_IDS)
TOGGLES = {"logging": "Логирование", "log_edits": "Уведомления о правках", "save_media": "Сохранять медиа"}


async def guard(handler, event, data):
    u = await db.touch(event.from_user)
    if not u["is_banned"]:
        return await handler(event, data)


router.message.middleware(guard)
router.callback_query.middleware(guard)


def number(command: CommandObject):
    try:
        return int((command.args or "").strip())
    except ValueError:
        return None


async def can_archive(bot: Bot, user_id, chat_id):
    """Лише власний чат або група/канал, де користувач є адміністратором."""
    if chat_id == user_id:
        return True
    if chat_id >= 0:
        return False
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError:
        return False
    return member.status in ("creator", "administrator")


async def broadcast(bot: Bot, text):
    sent = 0
    for row in await db.all_("SELECT user_id FROM users WHERE is_banned=0"):
        for _ in range(2):
            try:
                await bot.send_message(row["user_id"], text)
                sent += 1
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
                continue
            except TelegramAPIError as e:
                log.info("Розсилка, %s: %s", row["user_id"], e)
            break
        await asyncio.sleep(0.05)
    return sent


@router.message(CommandStart())
async def start(m: Message):
    u = await db.user(m.from_user.id)
    keyboard = None
    if config.WEBAPP_URL.startswith("https://"):
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="Открыть Mini App", web_app=WebAppInfo(url=config.WEBAPP_URL))]])
    keep = f"Архив хранится {config.RETENTION_HOURS} ч." if config.RETENTION_HOURS > 0 else "Архив хранится без срока."
    await m.answer(f"Telegram Business: {'подключён' if u['is_connected'] else 'не подключён'}.\n"
                   "Настройки Telegram → Автоматизация чатов → добавьте этого бота.\n"
                   f"{keep} Предупредите собеседников об архивировании.\n\n/stats /settings /ignore /unignore",
                   reply_markup=keyboard)


@router.message(Command("stats"))
async def stats(m: Message):
    s = await db.stats(m.from_user.id)
    await m.answer(f"Чатов: {s['chats']}\nСообщений: {s['messages']}\nПравок: {s['edits']}\nУдалений: {s['deleted']}")


async def menu(user_id):
    u = await db.user(user_id)
    rows = [[InlineKeyboardButton(text=f"{'✅' if u[k] else '❌'} {title}", callback_data=f"set:{k}")]
            for k, title in TOGGLES.items()]
    rows.append([InlineKeyboardButton(text="Архив в этот чат с ботом", callback_data="set:reset")])
    text = f"Настройки. Чат архива: {u['archive_chat_id'] or user_id}\nДругой чат: /set_archive <chat_id>"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("settings"))
async def settings(m: Message):
    text, keyboard = await menu(m.from_user.id)
    await m.answer(text, reply_markup=keyboard)


@router.callback_query(F.data.startswith("set:"))
async def toggle(q: CallbackQuery):
    key, uid = q.data[4:], q.from_user.id
    if key == "reset":
        await db.set_user(uid, "archive_chat_id", None)
    elif key in TOGGLES:
        await db.set_user(uid, key, not (await db.user(uid))[key])
    text, keyboard = await menu(uid)
    try:
        await q.message.edit_text(text, reply_markup=keyboard)
    except TelegramAPIError:
        pass
    await q.answer("Сохранено")


@router.message(Command("set_archive"))
async def set_archive(m: Message, command: CommandObject, bot: Bot):
    chat_id = number(command)
    if chat_id is None or not await can_archive(bot, m.from_user.id, chat_id):
        return await m.answer("Нужен ID группы или канала, где вы администратор и есть бот.")
    try:
        await bot.send_message(chat_id, "Этот чат назначен для архива.")
    except TelegramAPIError:
        return await m.answer("Бот не может писать в этот чат.")
    await db.set_user(m.from_user.id, "archive_chat_id", chat_id)
    await m.answer("Сохранено.")


@router.message(Command("ignore", "unignore"))
async def ignore(m: Message, command: CommandObject):
    chat_id = number(command)
    if chat_id is None:
        return await m.answer(f"Формат: /{command.command} <chat_id>")
    sql = ("INSERT OR IGNORE INTO ignored VALUES(?,?)" if command.command == "ignore"
           else "DELETE FROM ignored WHERE owner_id=? AND chat_id=?")
    await db.run(sql, m.from_user.id, chat_id)
    await m.answer("Список обновлён.")


@router.message(Command("admin"), admin)
async def panel(m: Message):
    s = await db.overview()
    await m.answer(f"Пользователей: {s['users']}\nПодключений: {s['connected']}\nСообщений: {s['messages']}\n"
                   f"Удалений: {s['deleted']}\nПравок: {s['edits']}\n\n"
                   "/users [страница]\n/ban <id>\n/unban <id>\n/broadcast <текст>")


@router.message(Command("users"), admin)
async def users(m: Message, command: CommandObject):
    page = max(number(command) or 1, 1)
    rows = await db.all_("SELECT * FROM users ORDER BY created_at DESC LIMIT 20 OFFSET ?", (page - 1) * 20)
    await m.answer("\n".join(f"{r['user_id']} @{r['username'] or '—'} {'🟢' if r['is_connected'] else '⚪'}"
                             f"{' 🚫' if r['is_banned'] else ''}" for r in rows) or "Пусто")


@router.message(Command("ban", "unban"), admin)
async def ban(m: Message, command: CommandObject):
    uid = number(command)
    if uid is None or uid in config.ADMIN_IDS or not await db.user(uid):
        return await m.answer("Укажите ID существующего пользователя (не админа).")
    await db.set_user(uid, "is_banned", command.command == "ban")
    await m.answer("Готово.")


@router.message(Command("broadcast"), admin)
async def send_all(m: Message, command: CommandObject, bot: Bot):
    if not command.args:
        return await m.answer("Формат: /broadcast текст")
    await m.answer(f"Отправлено: {await broadcast(bot, command.args[:4000])}")
