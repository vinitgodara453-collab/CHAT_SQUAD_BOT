"""Environment configuration for Multi-ID AI Group Chat Bot."""
import os
from dotenv import load_dotenv

load_dotenv()


def _get_env(*names: str, default: str = "") -> str:
    for name in names:
        val = os.getenv(name, "").strip().strip("\"'")
        if val:
            return val
    return default


def _parse_int_list(raw: str) -> list[int]:
    out: list[int] = []
    for part in str(raw or "").replace(" ", "").split(","):
        if not part:
            continue
        try:
            n = int(part)
            if n not in out:
                out.append(n)
        except ValueError:
            continue
    return out


# Required: Control Bot Token from @BotFather
BOT_TOKEN = _get_env("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Missing required setting in environment: BOT_TOKEN")

# Required: Owner / Admin numeric Telegram IDs (first ID is primary Owner)
ADMIN_IDS = _parse_int_list(_get_env("ADMIN_IDS", "ADMIN_ID", default="8841468118"))
if not ADMIN_IDS:
    raise RuntimeError("Missing required setting in environment: ADMIN_ID or ADMIN_IDS")
OWNER_ID = ADMIN_IDS[0]

# Telethon API credentials from https://my.telegram.org (needed to connect user IDs)
API_ID = int(_get_env("API_ID", default="0") or 0)
API_HASH = _get_env("API_HASH", default="")

# Optional Gemini API key for ultra-natural Hinglish/English group chats
GEMINI_API_KEY = _get_env("GEMINI_API_KEY", default="")
GEMINI_MODEL = _get_env("GEMINI_MODEL", default="gemini-2.5-flash")

# Branding
BOT_TITLE = _get_env("BOT_TITLE", default="CHAT SQUAD PRO")
SUPPORT_URL = _get_env("SUPPORT_URL", default="https://t.me/RADHEBHAI_OP")

# Payment defaults (editable live via /admin)
UPI_ID = _get_env("UPI_ID", default="")
UPI_NAME = _get_env("UPI_NAME", default=BOT_TITLE)

DEFAULT_PLANS = {
    "starter": {
        "name": "Starter",
        "badge": "⚡ STARTER",
        "days": 7,
        "price": float(_get_env("PLAN_STARTER_PRICE", default="199") or 199),
        "max_ids": 3,
        "daily_msgs": 150,
    },
    "pro": {
        "name": "Pro",
        "badge": "💎 PRO",
        "days": 30,
        "price": float(_get_env("PLAN_PRO_PRICE", default="499") or 499),
        "max_ids": 5,
        "daily_msgs": 600,
    },
    "vip": {
        "name": "VIP Lifetime",
        "badge": "👑 VIP",
        "days": 36500,
        "price": float(_get_env("PLAN_VIP_PRICE", default="1499") or 1499),
        "max_ids": 10,
        "daily_msgs": 2000,
    },
}

# Persistent SQLite DB path (auto-uses Railway /data volume if mounted)
_default_db = "/data/group_chat_bot.db" if os.path.isdir("/data") else "group_chat_bot.db"
SQLITE_PATH = _get_env("SQLITE_PATH", default=_default_db)

# Railway healthcheck port
_default_port = "8080" if os.getenv("RAILWAY_ENVIRONMENT") else "0"
PORT = int(_get_env("PORT", default=_default_port) or 0)
