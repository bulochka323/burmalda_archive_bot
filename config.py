import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
OWNER_ID = int(os.getenv("OWNER_ID") or 0)
WEBAPP_URL = os.getenv("WEBAPP_URL", "").rstrip("/")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT") or 8000)
DB_PATH = os.getenv("DB_PATH", "data/archive.db")
CACHE_MEDIA = os.getenv("CACHE_MEDIA", "false").lower() in ("1", "true", "yes")
MEDIA_DIR = os.getenv("MEDIA_DIR", "data/media")
