from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import config
import db
from api.auth import owner

router = APIRouter(prefix="/api", dependencies=[Depends(owner)])


class Settings(BaseModel):
    archive_chat: int
    ignored: list[int]
    logging: bool


@router.get("/stats")
async def stats():
    return await db.stats(config.OWNER_ID)


@router.get("/dialogs")
async def dialogs(q: str = ""):
    # SQLite бере інші стовпці з рядка, де date максимальна
    return await db.all_("""SELECT chat_id, chat_name, text, media_type, MAX(date) date, COUNT(*) count
        FROM messages WHERE owner_id=? GROUP BY chat_id
        HAVING SUM(instr(fold(text||' '||chat_name||' '||COALESCE(username,'')), ?) > 0) > 0 OR ?=''
        ORDER BY date DESC""", config.OWNER_ID, q.casefold(), q)


@router.get("/messages")
async def messages(tab: Literal["all", "deleted", "edited", "media"] = "all",
                   chat_id: int | None = None, q: str = "", offset: int = 0):
    where, args = ["owner_id=?"], [config.OWNER_ID]
    extra = {"deleted": "deleted=1", "edited": "edited=1", "media": "media_type IS NOT NULL"}.get(tab)
    if extra:
        where.append(extra)
    if chat_id is not None:
        where.append("chat_id=?")
        args.append(chat_id)
    if q:
        where.append("instr(fold(text||' '||sender_name||' '||chat_name||' '||COALESCE(username,'')), ?)>0")
        args.append(q.casefold())
    rows = await db.all_(f"SELECT * FROM messages WHERE {' AND '.join(where)} ORDER BY date DESC, id DESC LIMIT 100 OFFSET ?",
                         *args, max(offset, 0))
    for r in rows:
        r["history"] = await db.all_("SELECT old_text, date FROM edits WHERE msg=? ORDER BY id", r["id"]) if r["edited"] else []
        del r["file_id"], r["file_path"]
    return rows


@router.get("/settings")
async def get_settings(user: dict = Depends(owner)):
    c = await db.connection()
    return {"archive_chat": int(await db.get_setting("archive_chat", config.OWNER_ID)),
            "ignored": [r["chat_id"] for r in await db.all_("SELECT chat_id FROM ignored")],
            "logging": await db.get_setting("logging", "1") == "1",
            "user": user,
            "connection": {"enabled": bool(c and c["enabled"]), "can_reply": bool(c and c["can_reply"])}}


@router.post("/settings")
async def save_settings(s: Settings, request: Request):
    # Новий чат архіву приймаємо, лише якщо бот може його бачити
    if s.archive_chat != config.OWNER_ID:
        try:
            await request.app.state.bot.get_chat(s.archive_chat)
        except Exception:
            raise HTTPException(400, "Бот не бачить цей чат")
    await db.set_setting("archive_chat", s.archive_chat)
    await db.set_setting("logging", int(s.logging))
    await db.run("DELETE FROM ignored")
    for chat_id in set(s.ignored):
        await db.run("INSERT INTO ignored VALUES(?)", chat_id)
    return {"ok": True}
