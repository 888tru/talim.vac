import os
import asyncpg

# Получаем URL базы
DATABASE_URL = os.environ.get("DATABASE_URL")  # локально
if not DATABASE_URL:
    raise ValueError("DATABASE_URL не задана! Установи переменную окружения.")

# Функция подключения к базе
async def connect_db():
    return await asyncpg.connect(DATABASE_URL)

# Функция создания таблицы
async def create_table():
    conn = await connect_db()
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS vacancies (
            id SERIAL PRIMARY KEY,
            title TEXT,
            company TEXT,
            salary TEXT,
            location TEXT,
            employment TEXT,
            work_format TEXT,
            contact TEXT,
            description TEXT,
            link TEXT UNIQUE,
            source TEXT,
            original_date TEXT,
            sent BOOLEAN DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    await conn.close()