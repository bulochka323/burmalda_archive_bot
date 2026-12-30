"""Оновлює схему (з копією .bak) та перевіряє базу. Очистку за TTL не запускає."""
import asyncio
import db


async def main():
    await db.init()
    print("Версія схеми:", (await db.one("PRAGMA user_version"))[0])
    print("Цілісність:", (await db.one("PRAGMA integrity_check"))[0])
    print(await db.overview())
    await db.conn.close()

asyncio.run(main())
