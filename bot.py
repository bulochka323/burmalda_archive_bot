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


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not config.BOT_TOKEN or not config.OWNER_ID:
        raise SystemExit("Заповніть BOT_TOKEN та OWNER_ID у .env")
    await db.init()
    bot = Bot(config.BOT_TOKEN)
    dp = Dispatcher()
    dp.include_routers(commands.router, business.router)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.bot = bot
    app.include_router(api_router)
    app.mount("/", StaticFiles(directory=Path(__file__).parent / "webapp", html=True))
    server = uvicorn.Server(uvicorn.Config(app, host=config.HOST, port=config.PORT))

    polling = asyncio.create_task(dp.start_polling(bot, handle_signals=False, close_bot_session=False))
    polling.add_done_callback(lambda _: setattr(server, "should_exit", True))
    try:
        await server.serve()
    finally:
        with contextlib.suppress(RuntimeError):
            await dp.stop_polling()
        try:
            await polling
        finally:
            await bot.session.close()
            await db.conn.close()


if __name__ == "__main__":
    asyncio.run(main())
