import io
import os
from typing import Literal

from aiogram.exceptions import TelegramAPIError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

import config
import db
from api.auth import admin_user, current_user
from handlers.business import send_media
from handlers.commands import broadcast, can_archive

router = APIRouter(prefix="/api")
MIME = {"photo": "image/jpeg", "video": "video/mp4", "video_note": "video/mp4", "voice": "audio/ogg", "audio": "audio/mpeg"}


class Settings(BaseModel):
    archive_chat: int
    ignored: list[int] = Field(max_length=500)
    logging: bool
    log_edits: bool
    save_media: bool


class Broadcast(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


@router.get("/stats")
async def stats(user: dict = Depends(current_user)):
    return await db.stats(user["id"])


@router.get("/dialogs")
async def dialogs(q: str = "", offset: int = 0, user: dict = Depends(current_user)):
    return await db.all_("""SELECT chat_id, chat_name, text, media_type, MAX(date) date, COUNT(*) count
        FROM messages WHERE owner_id=? GROUP BY chat_id
        HAVING ?='' OR SUM(instr(fold(text||' '||chat_name||' '||COALESCE(username,'')), ?)>0)>0
        ORDER BY date DESC LIMIT 50 OFFSET ?""", user["id"], q, q.casefold(), max(offset, 0))


@router.get("/messages")
async def messages(tab: Literal["all", "deleted", "edited", "media"] = "all", chat_id: int | None = None,
                   q: str = "", offset: int = 0, user: dict = Depends(current_user)):
    where, args = ["owner_id=?"], [user["id"]]
    extra = {"deleted": "deleted=1", "edited": "edited=1", "media": "media_type IS NOT NULL"}.get(tab)
    if extra:
        where.append(extra)
    if chat_id is not None:
        where.append("chat_id=?")
        args.append(chat_id)
    if q:
        where.append("instr(fold(text||' '||sender_name||' '||chat_name||' '||COALESCE(username,'')), ?)>0")
        args.append(q.casefold())
    rows = await db.all_(f"SELECT * FROM messages WHERE {' AND '.join(where)} ORDER BY date DESC, id DESC LIMIT 50 OFFSET ?",
                         *args, max(offset, 0))
    for r in rows:
        r["history"] = await db.all_("SELECT old_text FROM edits WHERE msg=? ORDER BY id", r["id"]) if r["edited"] else []
        r["has_media"] = bool(r.pop("file_id") or r["file_path"])
        del r["file_path"]
    return rows


async def own_message(message_id, user_id):
    row = await db.one("SELECT * FROM messages WHERE id=? AND owner_id=?", message_id, user_id)
    if not row or not row["media_type"]:
        raise HTTPException(404, "Медиа не найдено")
    return row


@router.get("/media/{message_id}")
async def media(message_id: int, request: Request, user: dict = Depends(current_user)):
    row = await own_message(message_id, user["id"])
    mime = MIME.get(row["media_type"])
    if not mime:
        raise HTTPException(415, "Этот тип можно только отправить в чат")
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if row["file_path"] and os.path.exists(row["file_path"]):
        return FileResponse(row["file_path"], media_type=mime, headers=headers)
    if row["file_id"]:
        try:
            buffer = io.BytesIO()
            await request.app.state.bot.download(row["file_id"], destination=buffer)
            return Response(buffer.getvalue(), media_type=mime, headers=headers)
        except TelegramAPIError:
            pass
    raise HTTPException(404, "Файл недоступен")


@router.post("/media/{message_id}/send")
async def media_send(message_id: int, request: Request, user: dict = Depends(current_user)):
    await send_media(request.app.state.bot, await own_message(message_id, user["id"]))
    return {"ok": True}


@router.get("/settings")
async def get_settings(user: dict = Depends(current_user)):
    uid = user["id"]
    u, c = await db.user(uid), await db.connection(uid)
    return {"archive_chat": u["archive_chat_id"] or uid,
            "ignored": [r["chat_id"] for r in await db.all_("SELECT chat_id FROM ignored WHERE owner_id=?", uid)],
            "logging": bool(u["logging"]), "log_edits": bool(u["log_edits"]), "save_media": bool(u["save_media"]),
            "user": user, "is_admin": uid in config.ADMIN_IDS, "retention": config.RETENTION_HOURS,
            "connection": {"enabled": bool(c and c["enabled"]), "can_reply": bool(c and c["can_reply"])}}


@router.post("/settings")
async def save_settings(s: Settings, request: Request, user: dict = Depends(current_user)):
    uid = user["id"]
    if not await can_archive(request.app.state.bot, uid, s.archive_chat):
        raise HTTPException(400, "Чат архива: ваш ID или группа/канал, где вы администратор")
    for field in ("logging", "log_edits", "save_media"):
        await db.set_user(uid, field, getattr(s, field))
    await db.set_user(uid, "archive_chat_id", None if s.archive_chat == uid else s.archive_chat)
    await db.run("DELETE FROM ignored WHERE owner_id=?", uid)
    for chat_id in set(s.ignored):
        await db.run("INSERT INTO ignored VALUES(?,?)", uid, chat_id)
    return {"ok": True}


@router.get("/admin/overview", dependencies=[Depends(admin_user)])
async def overview():
    return {**await db.overview(), "list": await db.all_(
        "SELECT user_id, username, first_name, is_connected, is_banned FROM users ORDER BY created_at DESC LIMIT 200")}


@router.post("/admin/ban/{user_id}", dependencies=[Depends(admin_user)])
async def ban(user_id: int, banned: bool):
    if user_id in config.ADMIN_IDS:
        raise HTTPException(400, "Нельзя заблокировать администратора")
    await db.set_user(user_id, "is_banned", banned)
    return {"ok": True}


@router.post("/admin/broadcast", dependencies=[Depends(admin_user)])
async def send_all(b: Broadcast, request: Request):
    return {"sent": await broadcast(request.app.state.bot, b.text)}
