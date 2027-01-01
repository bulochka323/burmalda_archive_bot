import asyncio
import contextlib
import logging
from pathlib import Path

import uvicorn
from aiogram import Bot, Dispatcher
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import config
import db
from api.routes import router as api_router
from handlers import business, commands


async def cleanup():
    while True:
        try:
            await db.purge()
        except Exception:
            logging.exception("Очистка не вдалася")
        await asyncio.sleep(600)


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN or not config.ADMIN_IDS:
        raise SystemExit("Заповніть BOT_TOKEN та ADMIN_IDS у .env")
    await db.init()
    bot = Bot(config.BOT_TOKEN)
    dp = Dispatcher()
    dp.include_routers(commands.router, business.router)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.include_router(api_router)
    app.mount("/", StaticFiles(directory=Path(__file__).parent / "webapp", html=True))
    server = uvicorn.Server(uvicorn.Config(app, host=config.HOST, port=config.PORT))

    cleaner = asyncio.create_task(cleanup())
    
    # === ВАЖЛИВО: додано allowed_updates ===
    polling = asyncio.create_task(dp.start_polling(
        bot,
        handle_signals=False,
        close_bot_session=False,
        allowed_updates=[
            "message",
            "edited_message",
            "callback_query",
            "business_connection",
            "business_message",
            "edited_business_message",
            "deleted_business_messages",
        ]
    ))
    
    polling.add_done_callback(lambda _: setattr(server, "should_exit", True))
    try:
        await server.serve()
    finally:
        cleaner.cancel()
        with contextlib.suppress(RuntimeError):
            await dp.stop_polling()
        try:
            await polling
        finally:
            await bot.session.close()
            await db.conn.close()


if __name__ == "__main__":
    asyncio.run(main())
