import asyncio
import asyncpg
import os
from dotenv import load_dotenv

load_dotenv()

async def main():
    url = os.getenv("DATABASE_URL")
    conn = await asyncpg.connect(url)
    v = await conn.fetchval("SELECT version()")
    print(v)
    await conn.close()

asyncio.run(main())