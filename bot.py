import os
import csv
import asyncio
from urllib.parse import urlparse
from dotenv import load_dotenv
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from telegram.error import RetryAfter, TimedOut, Forbidden, BadRequest
import asyncpg
from utils import (
    TELEGRAM_MAPPING,
    ASTANAHUB_MAPPING,
    normalize_row,
)

# -------------------- Загрузка переменных окружения -------------------- #
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = int(os.getenv("CHAT_ID"))  # например: -1001234567890
DATABASE_URL = os.getenv("DATABASE_URL")
ADMIN_IDS = [5225209802]  # твой Telegram ID
MAX_SEND = 10  # максимум вакансий за один раз

# -------------------- Работа с базой данных -------------------- #
async def connect_db():
    return await asyncpg.connect(DATABASE_URL)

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

async def import_csv(file_path, mapping, source="telegram"):
    """Импорт CSV в базу с нормализацией и дедупликацией по link"""
    conn = await connect_db()
    added_count = 0

    with open(file_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            data = normalize_row(row, mapping, source)
            try:
                result = await conn.execute(
                    """
                    INSERT INTO vacancies (
                        title, company, salary, location,
                        employment, work_format, contact, description,
                        link, source, original_date
                    ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                    ON CONFLICT (link) DO NOTHING;
                    """,
                    data.get("title"),
                    data.get("company"),
                    data.get("salary"),
                    data.get("location"),
                    data.get("employment"),
                    data.get("work_format"),
                    data.get("contact"),
                    data.get("description"),
                    data.get("link"),
                    data.get("source"),
                    data.get("original_date"),
                )
                if result == "INSERT 0 1":
                    added_count += 1
            except Exception as e:
                print("Ошибка вставки:", e)

    await conn.close()
    return added_count

# -------------------- Форматирование сообщения -------------------- #
def format_message(row):
    desc = row.get("description") or ""
    if len(desc) > 700:
        desc = desc[:700] + "..."

    message = (
        f"━━━━━━━━━━━━━━━━━━\n"
        f"💼 <b>{row.get('title') or 'Без названия'}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"🏢 <b>Компания:</b> {row.get('company') or '—'}\n"
        f"💰 <b>Зарплата:</b> {row.get('salary') or '—'}\n"
        f"📍 <b>Локация:</b> {row.get('location') or '—'}\n"
        f"🕒 <b>Занятость:</b> {row.get('employment') or '—'}\n"
        f"💻 <b>Формат работы:</b> {row.get('work_format') or '—'}\n"
        f"📞 <b>Контакт:</b> {row.get('contact') or '—'}\n\n"
        f"📄 <b>Описание:</b>\n{desc}"
    )
    return message

def _build_button_url(row):
    """Возвращает безопасный URL для кнопки отклика или None."""
    raw_link = (row.get("link") or "").strip()
    if raw_link:
        parsed = urlparse(raw_link)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return raw_link

    # Для telegram-источника link хранит dedupe-ключ вида @channel_date_title
    # В этом случае делаем ссылку на канал.
    if raw_link.startswith("@"):
        channel = raw_link.split("_", 1)[0].lstrip("@")
        if channel:
            return f"https://t.me/{channel}"

    return None

# -------------------- Отправка вакансий -------------------- #
async def send_vacancies(bot: Bot, count=MAX_SEND):
    count = min(count, MAX_SEND)
    conn = await connect_db()

    rows = await conn.fetch("""
        SELECT * FROM vacancies
        WHERE sent = FALSE
        ORDER BY created_at ASC
        LIMIT $1
    """, count)

    if not rows:
        await conn.close()
        return 0

    sent_ok = 0

    for row in rows:
        message = format_message(row)
        button_url = _build_button_url(row)
        keyboard = None
        if button_url:
            keyboard = InlineKeyboardMarkup(
                [[InlineKeyboardButton("Откликнуться", url=button_url)]]
            )
        delivered = False
        retries = 0
        max_retries = 5

        while retries < max_retries:
            try:
                await bot.send_message(
                    chat_id=CHAT_ID,
                    text=message,
                    parse_mode="HTML",
                    reply_markup=keyboard,
                    disable_web_page_preview=False
                )
                delivered = True
                break
            except RetryAfter as e:
                print(f"Лимит Telegram! Ждём {e.retry_after} сек...")
                await asyncio.sleep(e.retry_after + 1)
            except TimedOut:
                print("Тайм-аут при отправке, ждём 5 сек...")
                await asyncio.sleep(5)
            except (Forbidden, BadRequest) as e:
                # Неправильный chat_id, нет прав бота в канале, и т.п.
                print(f"Фатальная ошибка отправки в CHAT_ID={CHAT_ID}: {e}")
                break
            except Exception as e:
                print(f"Ошибка при отправке: {e}")
                await asyncio.sleep(2)
            finally:
                retries += 1

        if delivered:
            await conn.execute("UPDATE vacancies SET sent=TRUE WHERE id=$1", row["id"])
            sent_ok += 1
            await asyncio.sleep(2)
        else:
            print(f"Вакансия id={row['id']} не отправлена. sent остается FALSE.")

    await conn.close()
    return sent_ok

# -------------------- Команда /send -------------------- #
async def send_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ У вас нет прав на эту команду.")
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
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ У вас нет прав на эту команду.")
        return

    conn = await connect_db()
    unsent_count = await conn.fetchval("SELECT COUNT(*) FROM vacancies WHERE sent = FALSE")
    total_count = await conn.fetchval("SELECT COUNT(*) FROM vacancies")
    await conn.close()

    await update.message.reply_text(
        f"📊 Всего вакансий: {total_count}\n"
        f"📤 Не отправлено (sent=FALSE): {unsent_count}"
    )

async def check_channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ У вас нет прав на эту команду.")
        return

    try:
        await context.bot.send_message(chat_id=CHAT_ID, text="Тест: бот имеет доступ к каналу.")
        await update.message.reply_text(f"✅ Канал доступен. CHAT_ID={CHAT_ID}")
    except Exception as e:
        await update.message.reply_text(f"❌ Не могу писать в канал CHAT_ID={CHAT_ID}: {e}")

# -------------------- Первые 10 вакансий -------------------- #
async def bootstrap(app):
    """Создаём таблицу, импортируем CSV и отправляем первые вакансии."""
    await create_table()

    imported_total = 0
    if os.path.exists("telegram.csv"):
        imported_total += await import_csv("telegram.csv", TELEGRAM_MAPPING, source="telegram")
    if os.path.exists("astanahub.csv"):
        imported_total += await import_csv("astanahub.csv", ASTANAHUB_MAPPING, source="astanahub")

    if imported_total:
        print(f"📥 Импортировано вакансий: {imported_total}")

    sent_count = await send_vacancies(app.bot, 10)
    if sent_count:
        print(f"✅ Первоначально отправлено {sent_count} вакансий")
    else:
        print("⚠ При старте отправка не выполнена (проверь CHAT_ID и права бота в канале)")

async def on_startup(app):
    # Не блокируем запуск polling: фоновой задачей делаем импорт/первую отправку.
    app.create_task(bootstrap(app))

# -------------------- Главная функция -------------------- #
if __name__ == "__main__":
    app = ApplicationBuilder().token(BOT_TOKEN).post_init(on_startup).build()

    # Регистрируем команду /send
    app.add_handler(CommandHandler("send", send_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("checkchannel", check_channel_command))

    print("Бот запущен...")

    # Запуск бота
    app.run_polling()
