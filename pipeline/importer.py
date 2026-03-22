from db import connect_db

RAW_FIELDS = [
    "source", "title", "company", "salary", "location",
    "employment", "work_format", "contact", "description",
    "link", "original_date"
]

async def insert_raw_many(vacancies: list[dict]) -> int:
    if not vacancies:
        return 0

    conn = await connect_db()
    try:
        rows = [tuple(v.get(f) for f in RAW_FIELDS) for v in vacancies]

        await conn.executemany("""
            INSERT INTO vacancies_raw (
                source, title, company, salary, location,
                employment, work_format, contact, description,
                link, original_date
            ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
        """, rows)

        return len(rows)
    finally:
        await conn.close()