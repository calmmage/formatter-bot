from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from dotenv import load_dotenv
from loguru import logger
from pathlib import Path

from botspot.core.bot_manager import BotManager

# Load environment variables
load_dotenv(Path(__file__).parent.parent / ".env")

from .routers.settings import router as settings_router  # noqa: E402
from .routers.drive import router as drive_router  # noqa: E402
from .exporters.hosts import configure_from_env  # noqa: E402
from .router import app, router as main_router  # noqa: E402

# Initialize bot and dispatcher.
# Settings router goes first so its commands match before the catch-all capture handler.
dp = Dispatcher()
dp.include_router(settings_router)
dp.include_router(drive_router)
dp.include_router(main_router)


def main(debug=False) -> None:
    import sys

    # loguru directly — avoid importing calmlib, whose v2 __init__ eagerly imports
    # rich/pymongo (undeclared deps). See notes-ai.
    logger.remove()
    logger.add(sys.stderr, level="DEBUG" if debug else "INFO")

    # Telegraph media host (NAS over the tailnet, public through Tailscale Funnel), if configured.
    configure_from_env()

    # Initialize Bot instance with a default parse mode
    bot = Bot(
        token=app.config.telegram_bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    # Initialize BotManager with default components
    bm = BotManager(
        bot=bot,
        error_handler={"enabled": True},
        ask_user={"enabled": True},
        bot_commands_menu={"enabled": True},
        message_aggregator={"enabled": True},
        # LLM titles (single-user bot -> allow_everyone). Title generation passes its own
        # cheap model override; this default is only a fallback for other LLM calls.
        llm_provider={"enabled": True, "allow_everyone": True, "default_model": "gpt-4.1-nano"},
    )

    # Setup dispatcher with our components
    bm.setup_dispatcher(dp)

    # Start polling
    dp.run_polling(bot)


if __name__ == "__main__":
    main()
