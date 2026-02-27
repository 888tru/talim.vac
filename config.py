import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")
CHAT_ID = int(os.getenv("CHAT_ID"))

TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "")
TG_PHONE = os.getenv("TG_PHONE", "")
TG_CHANNELS = [c.strip() for c in os.getenv("TG_CHANNELS", "").split(",") if c.strip()]

ADMIN_IDS = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x]

MAX_SEND = int(os.getenv("MAX_SEND", "10"))
MIN_TITLE_LEN = int(os.getenv("MIN_TITLE_LEN", "4"))
MIN_DESC_LEN = int(os.getenv("MIN_DESC_LEN", "40"))