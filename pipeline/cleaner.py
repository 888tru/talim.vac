from db import connect_db
from utils.normalize import build_fingerprint, is_good
from config import MIN_TITLE_LEN, MIN_DESC_LEN

async def process_raw_batch(limit: int = 500) -> dict:
    """
    Возвращает статистику:
    {seen, inserted_clean, skipped_bad, duplicates}
    """
    conn = await connect_db()

    seen = 0
    inserted_clean = 0
    skipped_bad = 0
    duplicates = 0

    try:
        rows = await conn.fetch("""
            SELECT * FROM vacancies_raw
            WHERE processed = FALSE
            ORDER BY created_at ASC
            LIMIT $1
        """, limit)

        if not rows:
            return {"seen": 0, "inserted_clean": 0, "skipped_bad": 0, "duplicates": 0}

        for row in rows:
            seen += 1
            v = dict(row)

            ok, _ = is_good(v, MIN_TITLE_LEN, MIN_DESC_LEN)
            if not ok:
                skipped_bad += 1
                await conn.execute("UPDATE vacancies_raw SET processed=TRUE WHERE id=$1", v["id"])
                continue

            fp = build_fingerprint(v)

            result = await conn.execute("""
                INSERT INTO vacancies_clean (
                    fingerprint, source, title, company, salary, location,
                    employment, work_format, contact, description, link, original_date
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                ON CONFLICT (fingerprint) DO NOTHING
            """,
            fp, v["source"], v["title"], v["company"], v["salary"], v["location"],
            v["employment"], v["work_format"], v["contact"], v["description"], v["link"], v["original_date"])

            # asyncpg возвращает строку вида "INSERT 0 1" или "INSERT 0 0"
            if result.endswith("1"):
                inserted_clean += 1
            else:
                duplicates += 1

            await conn.execute("UPDATE vacancies_raw SET processed=TRUE WHERE id=$1", v["id"])

        return {
            "seen": seen,
            "inserted_clean": inserted_clean,
            "skipped_bad": skipped_bad,
            "duplicates": duplicates
        }

    finally:
        await conn.close()