import os
import asyncio
from dotenv import load_dotenv
from telethon import TelegramClient

load_dotenv()

API_ID = int(os.getenv("TG_API_ID"))
API_HASH = os.getenv("TG_API_HASH")
PHONE = os.getenv("TG_PHONE")
SESSION = os.getenv("TG_SESSION_NAME", "tg_session")

async def main():
    client = TelegramClient(SESSION, API_ID, API_HASH)
    await client.connect()

    print("is_user_authorized:", await client.is_user_authorized())
    print("Sending code request to:", PHONE)

    res = await client.send_code_request(PHONE)
    print("send_code_request result:", res)

    await client.disconnect()

asyncio.run(main())