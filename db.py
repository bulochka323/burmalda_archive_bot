import os
import sqlite3
import time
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
""", f"""
CREATE TABLE users(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, is_connected INTEGER DEFAULT 0,
  archive_chat_id INTEGER, log_edits INTEGER DEFAULT 1, save_media INTEGER DEFAULT 1, logging INTEGER DEFAULT 1,
  created_at INTEGER DEFAULT (strftime('%s','now')), last_seen_at INTEGER, is_banned INTEGER DEFAULT 0);
INSERT OR IGNORE INTO users(user_id) SELECT user_id FROM connections UNION SELECT owner_id FROM messages;
UPDATE users SET is_connected=EXISTS(SELECT 1 FROM connections c WHERE c.user_id=users.user_id AND c.enabled);
UPDATE users SET archive_chat_id=(SELECT CAST(value AS INTEGER) FROM settings WHERE key='archive_chat'),
  logging=COALESCE((SELECT CAST(value AS INTEGER) FROM settings WHERE key='logging'),1) WHERE user_id={config.OWNER_ID};
CREATE TABLE ignored_new(owner_id INTEGER, chat_id INTEGER, PRIMARY KEY(owner_id, chat_id));
INSERT INTO ignored_new SELECT {config.OWNER_ID}, chat_id FROM ignored;
DROP TABLE ignored;
ALTER TABLE ignored_new RENAME TO ignored;
ALTER TABLE messages ADD COLUMN deleted_at INTEGER;
CREATE INDEX idx_date ON messages(date);
"""]


async def init():
    global conn
    os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
    conn = await aiosqlite.connect(config.DB_PATH)
    conn.row_factory = aiosqlite.Row
    # SQLite LIKE не ігнорує регістр кирилиці
    await conn.create_function("fold", 1, lambda s: (s or "").casefold())
    version = (await one("PRAGMA user_version"))[0]
    if version == 1:  # резервна копія перед оновленням старої бази
        backup = sqlite3.connect(config.DB_PATH + ".bak")
        await conn.backup(backup)
        backup.close()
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


async def touch(u):
    await run("""INSERT INTO users(user_id,username,first_name,last_seen_at) VALUES(?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name,
        last_seen_at=excluded.last_seen_at""", u.id, u.username, u.first_name, int(time.time()))
    return await user(u.id)


async def user(user_id):
    return await one("SELECT * FROM users WHERE user_id=?", user_id)


async def set_user(user_id, field, value):
    if field not in ("is_connected", "archive_chat_id", "log_edits", "save_media", "logging", "is_banned"):
        raise ValueError(field)
    await run(f"UPDATE users SET {field}=? WHERE user_id=?", value, user_id)


async def is_ignored(owner, chat_id):
    return bool(await one("SELECT 1 FROM ignored WHERE owner_id=? AND chat_id=?", owner, chat_id))


async def get_message(owner, chat_id, message_id):
    return await one("SELECT * FROM messages WHERE owner_id=? AND chat_id=? AND message_id=?", owner, chat_id, message_id)


async def stats(owner=None):
    where, args = ("WHERE owner_id=?", (owner,)) if owner else ("", ())
    row = await one(f"""SELECT COUNT(DISTINCT owner_id||':'||chat_id) chats, COUNT(*) messages,
        COALESCE(SUM(deleted),0) deleted FROM messages {where}""", *args)
    edits = await one(f"SELECT COUNT(*) FROM edits WHERE msg IN (SELECT id FROM messages {where})", *args)
    return {**dict(row), "edits": edits[0]}


async def overview():
    u = await one("SELECT COUNT(*), COALESCE(SUM(is_connected),0) FROM users")
    return {"users": u[0], "connected": u[1], **await stats()}


async def connection(owner):
    return await one("SELECT * FROM connections WHERE user_id=? ORDER BY enabled DESC, updated DESC", owner)


async def purge():
    if config.RETENTION_HOURS <= 0:
        return
    limit = int(time.time()) - config.RETENTION_HOURS * 3600
    for row in await all_("SELECT file_path FROM messages WHERE date<? AND file_path IS NOT NULL", limit):
        try:
            os.remove(row["file_path"])
        except FileNotFoundError:
            pass
    await run("DELETE FROM edits WHERE msg IN (SELECT id FROM messages WHERE date<?)", limit)
    await run("DELETE FROM messages WHERE date<?", limit)
