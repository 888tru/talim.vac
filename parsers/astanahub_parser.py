import os
import csv
import asyncio
import requests
from bs4 import BeautifulSoup

from db import connect_db
from pipeline.importer import insert_raw_many

BASE_URL = "https://astanahub.com/ru/vacancy/"
MAX_PAGES = int(os.getenv("ASTANAHUB_MAX_PAGES", "5"))
TIMEOUT = 15
DETAIL_DELAY_SEC = float(os.getenv("ASTANAHUB_DELAY_SEC", "0.4"))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123 Safari/537.36",
}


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


def _abs_url(href: str) -> str:
    if not href:
        return ""
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return "https://astanahub.com" + href
    return "https://astanahub.com/" + href


def _clean_text(s: str) -> str:
    return " ".join((s or "").replace("\xa0", " ").split()).strip()


def _parse_list_page(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")

    cards = []
    for a in soup.select("a[href*='/ru/vacancy/']"):
        href = a.get("href", "")
        link = _abs_url(href)
        if "/ru/vacancy/" not in link or link.rstrip("/") == BASE_URL.rstrip("/"):
            continue

        title = _clean_text(a.get_text(" ", strip=True))
        if not title:
            continue

        cards.append({"link": link, "title": title})

    # уберём дубли ссылок на странице
    uniq = {}
    for c in cards:
        uniq[c["link"]] = c
    return list(uniq.values())


def _parse_detail_page(html: str, link: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    title = _clean_text((soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else ""))

    desc_block = (
        soup.select_one(".vacancy__description")
        or soup.select_one(".vacancy-description")
        or soup.select_one(".content")
        or soup.find("main")
        or soup.body
    )
    desc = _clean_text(desc_block.get_text(" ", strip=True) if desc_block else "")

    return {
        "title": title,
        "description": desc[:4000],  # ограничим
        "company": "",
        "salary": "",
        "location": "",
        "employment": "",
        "work_format": "",
        "contact": "",
        "link": link,
    }


async def _get_async(session: requests.Session, url: str):
    """
    Обёртка для requests в треде, чтобы не блокировать event loop.
    """
    return await asyncio.to_thread(session.get, url, timeout=TIMEOUT)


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
    description = _pick(row, "description", "Description", "Описание")
    link = _pick(row, "link", "Link", "url", "URL", "Ссылка")
    original_date = _pick(row, "original_date", "Original date", "date", "Дата")

    if not (title or description):
        return {}

    return {
        "source": "astanahub",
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


async def import_astanahub_csv(path: str) -> int:
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for src_row in reader:
            raw = _csv_row_to_raw(src_row)
            if raw:
                rows.append(raw)
    return await insert_raw_many(rows)


async def fetch_new_astanahub_vacancies() -> list[dict]:
    """
    Парсит только новые вакансии AstanaHub.
    Курсор: parser_state(source='astanahub') хранит last_link
    """
    last_link = await _get_state("astanahub")
    new_items: list[dict] = []
    newest_link_this_run = None

    s = requests.Session()
    s.headers.update(HEADERS)

    try:
        for page in range(1, MAX_PAGES + 1):
            url = BASE_URL if page == 1 else f"{BASE_URL}?page={page}"
            try:
                r = await _get_async(s, url)
                r.raise_for_status()
            except requests.RequestException as e:
                print(f"[astanahub] list page error ({url}): {e}")
                break

            cards = _parse_list_page(r.text)
            if not cards:
                break

            # фиксируем “самую свежую” ссылку первой страницы
            if page == 1 and cards:
                newest_link_this_run = cards[0]["link"]

            stop = False
            for c in cards:
                if last_link and c["link"] == last_link:
                    stop = True
                    break

                try:
                    rd = await _get_async(s, c["link"])
                    rd.raise_for_status()
                except requests.RequestException as e:
                    print(f"[astanahub] detail error ({c['link']}): {e}")
                    continue

                d = _parse_detail_page(rd.text, c["link"])

                new_items.append({
                    "source": "astanahub",
                    "title": d.get("title") or c.get("title") or "",
                    "company": d.get("company", ""),
                    "salary": d.get("salary", ""),
                    "location": d.get("location", ""),
                    "employment": d.get("employment", ""),
                    "work_format": d.get("work_format", ""),
                    "contact": d.get("contact", ""),
                    "description": d.get("description", ""),
                    "link": d.get("link", c.get("link", "")),
                    "original_date": "",
                })

                await asyncio.sleep(DETAIL_DELAY_SEC)

            if stop:
                break
    finally:
        s.close()

    # обновляем курсор: “самая свежая ссылка с 1-й страницы”
    if newest_link_this_run:
        await _set_state("astanahub", newest_link_this_run)

    return new_items
