from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

import config
import db

router = Router()
router.message.filter(F.chat.type == "private", F.from_user.id == config.OWNER_ID)


def chat_arg(command: CommandObject):
    try:
        return int((command.args or "").strip())
    except ValueError:
        return None


@router.message(CommandStart())
async def start(m: Message):
    c = await db.connection()
    status = "підключено" if c and c["enabled"] else "не підключено"
    keyboard = None
    if config.WEBAPP_URL.startswith("https://"):
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text="Відкрити Mini App", web_app=WebAppInfo(url=config.WEBAPP_URL))]])
    await m.answer(f"Вітаю! Telegram Business: {status}.\n\n"
                   "1. У @BotFather увімкніть Business Mode (Secretary Mode) для бота.\n"
                   "2. У Telegram: Налаштування → Автоматизація чатів.\n"
                   "3. Додайте username цього бота й виберіть чати.\n\n"
                   "Команди: /stats, /set_archive, /ignore, /unignore", reply_markup=keyboard)


@router.message(Command("stats"))
async def stats(m: Message):
    s = await db.stats(config.OWNER_ID)
    await m.answer(f"Чатів: {s['chats']}\nПовідомлень: {s['messages']}\nПравок: {s['edits']}\nВидалень: {s['deleted']}")


@router.message(Command("set_archive"))
async def set_archive(m: Message, command: CommandObject, bot: Bot):
    chat_id = chat_arg(command)
    if chat_id is None:
        return await m.answer("Формат: /set_archive -1001234567890")
    try:
        await bot.send_message(chat_id, "Цей чат призначено для архіву.")
    except TelegramAPIError:
        return await m.answer("Не можу писати в цей чат. Додайте туди бота з правом публікації.")
    await db.set_setting("archive_chat", chat_id)
    await m.answer("Архівний чат збережено.")


@router.message(Command("ignore", "unignore"))
async def ignore(m: Message, command: CommandObject):
    chat_id = chat_arg(command)
    if chat_id is None:
        return await m.answer(f"Формат: /{command.command} <chat_id>")
    sql = "INSERT OR IGNORE INTO ignored VALUES(?)" if command.command == "ignore" else "DELETE FROM ignored WHERE chat_id=?"
    await db.run(sql, chat_id)
    await m.answer("Чорний список оновлено.")
