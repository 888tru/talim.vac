import os
import asyncio
from urllib.parse import quote_plus
from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

load_dotenv()
API_ID = int(os.getenv("TG_API_ID"))
API_HASH = os.getenv("TG_API_HASH")
SESSION = os.getenv("TG_SESSION_NAME", "tg_session")


async def main():
    client = TelegramClient(SESSION, API_ID, API_HASH)
    await client.connect()

    if await client.is_user_authorized():
        print("Already authorized.")
        await client.disconnect()
        return

    while not await client.is_user_authorized():
        qr = await client.qr_login()
        print("Open this link in Telegram to confirm login:")
        print(qr.url)
        print("QR image URL:")
        print(f"https://api.qrserver.com/v1/create-qr-code/?size=360x360&data={quote_plus(qr.url)}")
        print("Steps: Telegram app -> Settings -> Devices -> Link Desktop Device")

        try:
            try:
                await qr.wait(timeout=120)
            except SessionPasswordNeededError:
                pwd = input("2FA password: ").strip()
                await client.sign_in(password=pwd)
        except TimeoutError:
            print("QR login timed out. Generating a fresh QR...")

    print("QR login successful. Session saved to:", f"{SESSION}.session")
    await client.disconnect()


asyncio.run(main())
