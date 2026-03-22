import asyncpg
from config import DATABASE_URL

async def connect_db():
    return await asyncpg.connect(DATABASE_URL)

async def create_tables():
    conn = await connect_db()
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS parser_state (
            source TEXT PRIMARY KEY,
            last_key TEXT
        );
        """)
    try:
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS vacancies_raw (
            id BIGSERIAL PRIMARY KEY,
            source TEXT NOT NULL,
            title TEXT,
            company TEXT,
            salary TEXT,
            location TEXT,
            employment TEXT,
            work_format TEXT,
            contact TEXT,
            description TEXT,
            link TEXT,
            original_date TEXT,
            processed BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_raw_processed_created
            ON vacancies_raw (processed, created_at);

        CREATE TABLE IF NOT EXISTS vacancies_clean (
            id BIGSERIAL PRIMARY KEY,
            fingerprint TEXT NOT NULL UNIQUE,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            company TEXT,
            salary TEXT,
            location TEXT,
            employment TEXT,
            work_format TEXT,
            contact TEXT,
            description TEXT NOT NULL,
            link TEXT,
            original_date TEXT,
            sent BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE INDEX IF NOT EXISTS idx_clean_sent_created
            ON vacancies_clean (sent, created_at);
        """)
    finally:
        await conn.close()