"""Entry point for Multi-ID AI Group Chat Bot (aiogram 3 + Telethon + SQLite + Railway healthcheck)."""
import asyncio
import logging
import ssl
from typing import Any, Awaitable, Callable

import certifi
from aiohttp import web
from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, CallbackQuery, Message, TelegramObject

import config
import db
import session_manager
from handlers import admin, chat_ctrl, home, payments, personas

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


class GuardMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is not None:
            u, _ = db.upsert_user(user.id, user.full_name or user.first_name or "User", user.username or "")
            if not db.is_admin(user.id):
                if u.get("is_banned"):
                    if isinstance(event, CallbackQuery):
                        try:
                            await event.answer("🚫 You are banned.", show_alert=True)
                        except Exception:
                            pass
                    elif isinstance(event, Message):
                        await event.answer("🚫 Aapka access ban kar diya gaya hai.")
                    return None
                if db.get_setting("maintenance", False):
                    if isinstance(event, CallbackQuery):
                        try:
                            await event.answer("🛠 Maintenance chal raha hai. Thodi der baad try karein.", show_alert=True)
                        except Exception:
                            pass
                    elif isinstance(event, Message):
                        await event.answer("🛠 Bot abhi maintenance par hai. Jaldi wapas aayega!")
                    return None
        return await handler(event, data)


async def _start_health_server() -> web.AppRunner | None:
    if not config.PORT:
        return None
    app = web.Application()

    async def _health(_: web.Request) -> web.Response:
        return web.json_response({"ok": True, "live_campaigns": session_manager.running_count()})

    app.router.add_get("/", _health)
    app.router.add_get("/health", _health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", config.PORT)
    await site.start()
    logger.info("Health server listening on port %s", config.PORT)
    return runner


async def main() -> None:
    # Start Railway healthcheck server first so deployment stays green during startup
    runner = await _start_health_server()

    db.init_db()
    logger.info("Database ready at %s", config.SQLITE_PATH)

    ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    session = AiohttpSession()
    session._connector_init["ssl"] = ssl_ctx  # type: ignore[attr-defined]

    bot = Bot(
        token=config.BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    guard = GuardMiddleware()
    dp.message.outer_middleware(guard)
    dp.callback_query.outer_middleware(guard)

    # Router registration order
    dp.include_router(admin.router)
    dp.include_router(payments.router)
    dp.include_router(personas.router)
    dp.include_router(chat_ctrl.router)
    dp.include_router(home.router)

    try:
        await bot.set_my_commands([
            BotCommand(command="start", description="Open Dashboard"),
            BotCommand(command="help", description="Setup Guide"),
            BotCommand(command="admin", description="Owner Admin Panel"),
        ])
    except Exception:
        pass

    logger.info("Starting %s polling...", config.BOT_TITLE)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await session_manager.stop_all()
        await bot.session.close()
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
