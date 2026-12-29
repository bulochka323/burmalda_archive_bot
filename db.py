import os
import aiosqlite
import config

conn: aiosqlite.Connection

MIGRATIONS = ["""
CREATE TABLE connections(id TEXT PRIMARY KEY, user_id INTEGER, can_reply INTEGER, enabled INTEGER, updated INTEGER);
CREATE TABLE messages(id INTEGER PRIMARY KEY, owner_id INTEGER, connection_id TEXT, chat_id INTEGER, chat_name TEXT,
  message_id INTEGER, sender_id INTEGER, sender_name TEXT, username TEXT, text TEXT, media_type TEXT, file_id TEXT,
  file_path TEXT, date INTEGER, is_outgoing INTEGER, deleted INTEGER DEFAULT 0, edited INTEGER DEFAULT 0,
  UNIQUE(owner_id, chat_id, message_id));
CREATE TABLE edits(id INTEGER PRIMARY KEY, msg INTEGER, old_text TEXT, new_text TEXT, old_file_id TEXT, date INTEGER);
CREATE TABLE ignored(chat_id INTEGER PRIMARY KEY);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX idx_chat ON messages(owner_id, chat_id, date);
"""]


async def init():
    global conn
    os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
    conn = await aiosqlite.connect(config.DB_PATH)
    conn.row_factory = aiosqlite.Row
    # SQLite LIKE не ігнорує регістр кирилиці
    await conn.create_function("fold", 1, lambda s: (s or "").casefold())
    version = (await one("PRAGMA user_version"))[0]
    for n, script in enumerate(MIGRATIONS[version:], version + 1):
        await conn.executescript(f"BEGIN;{script}PRAGMA user_version={n};COMMIT;")


async def run(sql, *args):
    cur = await conn.execute(sql, args)
    await conn.commit()
    return cur


async def all_(sql, *args):
    async with conn.execute(sql, args) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def one(sql, *args):
    async with conn.execute(sql, args) as cur:
        return await cur.fetchone()


async def get_setting(key, default=None):
    row = await one("SELECT value FROM settings WHERE key=?", key)
    return row[0] if row else default


async def set_setting(key, value):
    await run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, str(value))


async def is_ignored(chat_id):
    return bool(await one("SELECT 1 FROM ignored WHERE chat_id=?", chat_id))


async def get_message(owner, chat_id, message_id):
    return await one("SELECT * FROM messages WHERE owner_id=? AND chat_id=? AND message_id=?", owner, chat_id, message_id)


async def stats(owner):
    row = await one("""SELECT COUNT(DISTINCT chat_id) chats, COUNT(*) messages,
        COALESCE(SUM(deleted),0) deleted FROM messages WHERE owner_id=?""", owner)
    edits = await one("SELECT COUNT(*) FROM edits e JOIN messages m ON m.id=e.msg WHERE m.owner_id=?", owner)
    return {**dict(row), "edits": edits[0]}


async def connection():
    return await one("SELECT * FROM connections WHERE user_id=? ORDER BY enabled DESC, updated DESC", config.OWNER_ID)
