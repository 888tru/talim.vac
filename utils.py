# mapping для Telegram CSV
TELEGRAM_MAPPING = {
    "title": "title",
    "company": "company",
    "salary": "salary",
    "location": "location",
    "work_format": "work_format",
    "contact": "contact",
    "description": "description",
    "channel": "channel",
    "date": "date"
}

# mapping для AstanaHub CSV
ASTANAHUB_MAPPING = {
    "title": "Название",
    "company": "Компания",
    "salary": "Зарплата",
    "location": "Локация",
    "employment": "Занятость",
    "description": "Описание",
    "link": "Ссылка",
    "date": "Дата"  # если есть дата в CSV, можно добавить, иначе оставляем пустой
}

def normalize_row(row, mapping, source):
    # формируем link
    link = row.get(mapping.get("link", "")) or ""
    if not link:
        # безопасно берем channel, date, title если есть
        channel = row.get(mapping.get("channel", "")) or ""
        date = row.get(mapping.get("date", "")) or ""
        title = row.get(mapping.get("title", "")) or ""
        link = f"{channel}_{date}_{title}".strip("_")

    return {
        "title": row.get(mapping.get("title", "")) or "",
        "company": row.get(mapping.get("company", "")) or "",
        "salary": row.get(mapping.get("salary", "")) or "",
        "location": row.get(mapping.get("location", "")) or "",
        "employment": row.get(mapping.get("employment", "")) or "",
        "work_format": row.get(mapping.get("work_format", "")) or "",
        "contact": row.get(mapping.get("contact", "")) or "",
        "description": row.get(mapping.get("description", "")) or "",
        "link": link,
        "source": source,
        "original_date": row.get(mapping.get("date", "")) or ""
    }