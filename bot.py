import os
import asyncio
from urllib.parse import urlparse

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from telegram.error import RetryAfter, TimedOut, Forbidden, BadRequest

from config import BOT_TOKEN, CHAT_ID, ADMIN_IDS, MAX_SEND
from db import create_tables, connect_db
from pipeline.cleaner import process_raw_batch
from parsers.telegram_parser import import_telegram_csv
from parsers.astanahub_parser import import_astanahub_csv, fetch_new_astanahub_vacancies
from parsers.telegram_parser import fetch_new_telegram_vacancies
from pipeline.importer import insert_raw_many


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS



async def auto_pipeline(app):
    while True:
        try:
            tg = await fetch_new_telegram_vacancies()
            if tg:
                await insert_raw_many(tg)

            ah = await fetch_new_astanahub_vacancies()
            if ah:
                await insert_raw_many(ah)

            await process_raw_batch(limit=2000)
            await send_vacancies(app.bot, count=10)
        except Exception as e:
            # keep the loop alive; log the failure
            print(f"[auto_pipeline] error: {e}")

        await asyncio.sleep(120)

def format_message(row: dict) -> str:
    desc = (row.get("description") or "").strip()
    if len(desc) > 700:
        desc = desc[:700] + "..."

    return (
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💼 <b>{row.get('title') or 'Без названия'}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"🏢 <b>Компания:</b> {row.get('company') or '—'}\n"
        f"💰 <b>Зарплата:</b> {row.get('salary') or '—'}\n"
        f"📍 <b>Локация:</b> {row.get('location') or '—'}\n"
        f"🕒 <b>Занятость:</b> {row.get('employment') or '—'}\n"
        f"💻 <b>Формат:</b> {row.get('work_format') or '—'}\n"
        f"📞 <b>Контакт:</b> {row.get('contact') or '—'}\n\n"
        f"📄 <b>Описание:</b>\n{desc}"
    )


def build_button_url(row: dict):
    raw_link = (row.get("link") or "").strip()
    if raw_link:
        parsed = urlparse(raw_link)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return raw_link

    # если ссылка суррогатная — не ставим кнопку
    return None


async def send_vacancies(bot, count: int):
    count = min(count, MAX_SEND)
    conn = await connect_db()

    try:
        rows = await conn.fetch("""
            SELECT * FROM vacancies_clean
            WHERE sent = FALSE
            ORDER BY created_at ASC
            LIMIT $1
        """, count)

        if not rows:
            return 0

        sent_ok = 0

        for row in rows:
            r = dict(row)
            text = format_message(r)
            url = build_button_url(r)

            keyboard = None
            if url:
                keyboard = InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Откликнуться", url=url)]]
                )

            delivered = False
            retries = 0
            max_retries = 5

            while retries < max_retries:
                try:
                    await bot.send_message(
                        chat_id=CHAT_ID,
                        text=text,
                        parse_mode="HTML",
                        reply_markup=keyboard,
                        disable_web_page_preview=True
                    )
                    delivered = True
                    break
                except RetryAfter as e:
                    await asyncio.sleep(e.retry_after + 1)
                except TimedOut:
                    await asyncio.sleep(5)
                except (Forbidden, BadRequest) as e:
                    print(f"Фатальная ошибка отправки в CHAT_ID={CHAT_ID}: {e}")
                    break
                except Exception as e:
                    print("Ошибка отправки:", e)
                    await asyncio.sleep(2)
                finally:
                    retries += 1

            if delivered:
                await conn.execute("UPDATE vacancies_clean SET sent=TRUE WHERE id=$1", r["id"])
                sent_ok += 1
                await asyncio.sleep(1)

        return sent_ok

    finally:
        await conn.close()


async def importcsv_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Нет прав.")
        return

    # ожидаем файлы в корне проекта: telegram.csv и astanahub.csv
    total = 0
    if os.path.exists("telegram.csv"):
        added = await import_telegram_csv("telegram.csv")
        total += added
    if os.path.exists("astanahub.csv"):
        added = await import_astanahub_csv("astanahub.csv")
        total += added

    await update.message.reply_text(f"📥 Импорт в RAW завершён. Добавлено строк: {total}")


async def clean_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Нет прав.")
        return

    stats = await process_raw_batch(limit=1000)
    await update.message.reply_text(
        "🧼 Очистка RAW → CLEAN:\n"
        f"👀 просмотрено: {stats['seen']}\n"
        f"✅ добавлено в clean: {stats['inserted_clean']}\n"
        f"🗑 плохих пропущено: {stats['skipped_bad']}\n"
        f"🔁 дублей: {stats['duplicates']}"
    )


async def send_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Нет прав.")
        return

    try:
        count = int(context.args[0]) if context.args else MAX_SEND
    except:
        count = MAX_SEND

    sent_count = await send_vacancies(context.bot, count)
    if sent_count:
        await update.message.reply_text(f"✅ Отправлено {sent_count} вакансий.")
    else:
        await update.message.reply_text("⚠ Нет новых вакансий для отправки.")


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Нет прав.")
        return

    conn = await connect_db()
    try:
        raw_total = await conn.fetchval("SELECT COUNT(*) FROM vacancies_raw")
        raw_unprocessed = await conn.fetchval("SELECT COUNT(*) FROM vacancies_raw WHERE processed=FALSE")

        clean_total = await conn.fetchval("SELECT COUNT(*) FROM vacancies_clean")
        clean_unsent = await conn.fetchval("SELECT COUNT(*) FROM vacancies_clean WHERE sent=FALSE")

        await update.message.reply_text(
            "📊 Статистика:\n"
            f"RAW всего: {raw_total}\n"
            f"RAW не обработано: {raw_unprocessed}\n\n"
            f"CLEAN всего: {clean_total}\n"
            f"CLEAN не отправлено: {clean_unsent}"
        )
    finally:
        await conn.close()


async def checkchannel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Нет прав.")
        return

    try:
        await context.bot.send_message(chat_id=CHAT_ID, text="✅ Тест: бот имеет доступ к каналу.")
        await update.message.reply_text(f"✅ Канал доступен. CHAT_ID={CHAT_ID}")
    except Exception as e:
        await update.message.reply_text(f"❌ Не могу писать в канал CHAT_ID={CHAT_ID}: {e}")


async def on_startup(app):
    # создаём таблицы при старте
    await create_tables()
    # запускаем фоновый сбор/очистку/рассылку
    app.create_task(auto_pipeline(app))


def main():
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(on_startup).build()

    app.add_handler(CommandHandler("importcsv", importcsv_command))
    app.add_handler(CommandHandler("clean", clean_command))
    app.add_handler(CommandHandler("send", send_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("checkchannel", checkchannel_command))

    print("Бот запущен...")
    app.run_polling()


if __name__ == "__main__":
    main()
