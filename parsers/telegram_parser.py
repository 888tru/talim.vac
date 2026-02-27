import os
import re
import csv
import asyncio
from datetime import timezone

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from db import connect_db
from pipeline.importer import insert_raw_many


# -------------------- Настройки из .env -------------------- #
TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "")
TG_PHONE = os.getenv("TG_PHONE", "")
TG_CHANNELS = [c.strip() for c in os.getenv("TG_CHANNELS", "").split(",") if c.strip()]
SESSION_NAME = os.getenv("TG_SESSION_NAME", "tg_session")


# -------------------- DB state (курсор) -------------------- #
async def _get_state(key: str) -> str | None:
    conn = await connect_db()
    try:
        return await conn.fetchval("SELECT last_key FROM parser_state WHERE source=$1", key)
    finally:
        await conn.close()


async def _set_state(key: str, last_key: str):
    conn = await connect_db()
    try:
        await conn.execute("""
            INSERT INTO parser_state(source, last_key)
            VALUES ($1,$2)
            ON CONFLICT (source) DO UPDATE SET last_key=EXCLUDED.last_key
        """, key, last_key)
    finally:
        await conn.close()


# -------------------- Helpers -------------------- #
def _post_link(channel_username: str, message_id: int) -> str:
    u = channel_username.lstrip("@")
    return f"https://t.me/{u}/{message_id}"


def clean_text(text: str) -> str:
    """
    Небольшая чистка текста.
    Можешь расширить под свои шаблоны.
    """
    if not text:
        return ""

    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip()

    # убираем частые мусорные хвосты (пример)
    junk_patterns = [
        r"подписывайтесь.*$",
        r"отправляйте резюме.*$",
    ]
    low = text.lower()
    for p in junk_patterns:
        low = re.sub(p, "", low, flags=re.IGNORECASE).strip()

    return low.strip()


def is_vacancy(text: str) -> bool:
    """
    Очень простая эвристика вакансии.
    Лучше подстрой под твои каналы (ключевые слова).
    """
    if not text:
        return False

    t = text.lower()
    must_have_any = ["вакан", "требу", "обязан", "услов", "salary", "зп", "зарплат", "оплата"]
    if any(k in t for k in must_have_any):
        # отсекаем явный спам
        bad = ["курс", "обучение", "вебинар", "реклама"]
        if any(b in t for b in bad):
            return False
        return True

    return False


def parse_vacancy(text: str, channel: str, dt) -> dict:
    """
    Парсим текст поста → поля вакансии.
    Это базовая версия. Если у тебя был свой продвинутый parse — вставь его сюда.
    """
    raw = text
    text = clean_text(text)

    # попытка вытащить заголовок по первой строке/фразе
    title = ""
    company = ""
    salary = ""
    location = ""
    employment = ""
    work_format = ""
    contact = ""

    # Примитив: заголовок = первые 80 символов или первая строка (если был перенос)
    title = raw.split("\n", 1)[0].strip() if "\n" in raw else raw[:80].strip()
    title = title.replace("Вакансия:", "").replace("Vacancy:", "").strip()

    # Контакт: email/telegram username
    email = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", raw)
    if email:
        contact = email.group(0)

    tg_user = re.search(r"@[\w\d_]{4,}", raw)
    if tg_user and not contact:
        contact = tg_user.group(0)

    # Salary: простая попытка
    sal = re.search(r"(\d{2,3}\s?\d{3}|\d{2,3}\.\d{3})\s*(тг|kzt|тенге|₸)", raw.lower())
    if sal:
        salary = sal.group(0)

    # Location / Remote (очень базово)
    if "remote" in raw.lower() or "удален" in raw.lower():
        work_format = "Remote"

    return {
        "title": title,
        "company": company,
        "salary": salary,
        "location": location,
        "employment": employment,
        "work_format": work_format,
        "contact": contact,
        "description": raw.strip(),
        "source_channel": channel,
        "date": dt.isoformat() if dt else "",
    }


def _pick(row: dict, *keys: str) -> str:
    for key in keys:
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _csv_row_to_raw(row: dict) -> dict:
    title = _pick(row, "title", "Title", "vacancy", "Вакансия")
    company = _pick(row, "company", "Company", "employer", "Компания")
    salary = _pick(row, "salary", "Salary", "Зарплата")
    location = _pick(row, "location", "Location", "Локация", "Город")
    employment = _pick(row, "employment", "Employment", "Занятость")
    work_format = _pick(row, "work_format", "Work format", "Формат")
    contact = _pick(row, "contact", "Contact", "Контакт")
    description = _pick(row, "description", "Description", "Описание", "text")
    link = _pick(row, "link", "Link", "url", "URL", "Ссылка")
    original_date = _pick(row, "original_date", "Original date", "date", "Дата")

    if not (title or description):
        return {}

    return {
        "source": "telegram",
        "title": title,
        "company": company,
        "salary": salary,
        "location": location,
        "employment": employment,
        "work_format": work_format,
        "contact": contact,
        "description": description,
        "link": link,
        "original_date": original_date,
    }


async def import_telegram_csv(path: str) -> int:
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for src_row in reader:
            raw = _csv_row_to_raw(src_row)
            if raw:
                rows.append(raw)
    return await insert_raw_many(rows)


# -------------------- Главная функция парсинга -------------------- #
async def fetch_new_telegram_vacancies() -> list[dict]:
    """
    Читает новые сообщения из TG_CHANNELS и возвращает список вакансий
    в формате RAW (для insert_raw_many).
    """

    if not (TG_API_ID and TG_API_HASH and TG_PHONE and TG_CHANNELS):
        return []

    client = TelegramClient(SESSION_NAME, TG_API_ID, TG_API_HASH)
    await client.connect()

    # Логин один раз (на первом запуске)
    if not await client.is_user_authorized():
        await client.send_code_request(TG_PHONE)
        code = input("Telegram code: ").strip()
        try:
            await client.sign_in(TG_PHONE, code)
        except SessionPasswordNeededError:
            pwd = input("2FA password: ").strip()
            await client.sign_in(password=pwd)

    all_vacancies: list[dict] = []

    try:
        for ch in TG_CHANNELS:
            state_key = f"telegram:{ch}"
            last_id_str = await _get_state(state_key)
            last_id = int(last_id_str) if last_id_str and last_id_str.isdigit() else 0

            entity = await client.get_entity(ch)

            new_last_id = last_id

            # reverse=True -> идём от старых к новым
            async for msg in client.iter_messages(entity, min_id=last_id, reverse=True):
                if not msg.message:
                    continue

                if msg.id > new_last_id:
                    new_last_id = msg.id

                text = msg.message
                if not is_vacancy(text):
                    continue

                v = parse_vacancy(text, ch, msg.date)
                link = _post_link(ch, msg.id)

                all_vacancies.append({
                    "source": "telegram",
                    "title": v.get("title", ""),
                    "company": v.get("company", ""),
                    "salary": v.get("salary", ""),
                    "location": v.get("location", ""),
                    "employment": v.get("employment", ""),
                    "work_format": v.get("work_format", ""),
                    "contact": v.get("contact", ""),
                    "description": v.get("description", ""),
                    "link": link,
                    "original_date": (msg.date.replace(tzinfo=timezone.utc).isoformat()),
                })

            if new_last_id > last_id:
                await _set_state(state_key, str(new_last_id))

            await asyncio.sleep(0.6)

        return all_vacancies

    finally:
        await client.disconnect()
