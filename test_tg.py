import asyncio
from parsers.telegram_parser import fetch_new_telegram_vacancies

async def main():
    vacancies = await fetch_new_telegram_vacancies()
    print("Найдено вакансий:", len(vacancies))

    for v in vacancies[:3]:
        print("-----")
        print("Title:", v["title"])
        print("Link:", v["link"])

asyncio.run(main())