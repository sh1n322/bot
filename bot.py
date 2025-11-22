import asyncio
import logging
import os
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web
import aiosqlite
from datetime import datetime

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Конфигурация
BOT_TOKEN = os.getenv('BOT_TOKEN')
WEBHOOK_HOST = os.getenv('RAILWAY_STATIC_URL', 'https://your-app-name.up.railway.app')
WEBHOOK_PATH = f"/webhook/{BOT_TOKEN}"
WEBHOOK_URL = f"{WEBHOOK_HOST}{WEBHOOK_PATH}"

if not BOT_TOKEN:
    logger.error("BOT_TOKEN не установлен!")
    exit(1)

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
# Клавиатуры
def get_main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🎯 Мои навыки"), KeyboardButton(text="➕ Добавить навык")],
            [KeyboardButton(text="🔍 Поиск"), KeyboardButton(text="👤 Профиль")],
            [KeyboardButton(text="📚 Помощь")]
        ],
        resize_keyboard=True
    )

def get_back_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="⬅️ Назад")]],
        resize_keyboard=True
    )

# Состояния
class UserStates(StatesGroup):
    waiting_for_skill = State()
    waiting_for_search = State()
# База данных
async def init_db():
    async with aiosqlite.connect("skillswap.db") as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER UNIQUE,
                username TEXT,
                full_name TEXT,
                created_at TIMESTAMP
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS skills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                skill_name TEXT,
                created_at TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            )
        ''')
        await db.commit()
    logger.info("База данных инициализирована")

async def add_user(user_id: int, username: str, full_name: str):
    async with aiosqlite.connect("skillswap.db") as db:
        await db.execute(
            "INSERT OR REPLACE INTO users (user_id, username, full_name, created_at) VALUES (?, ?, ?, ?)",
            (user_id, username, full_name, datetime.now())
        )
        await db.commit()

async def add_skill(user_id: int, skill_name: str):
    async with aiosqlite.connect("skillswap.db") as db:
        await db.execute(
            "INSERT INTO skills (user_id, skill_name, created_at) VALUES (?, ?, ?)",
            (user_id, skill_name, datetime.now())
        )
        await db.commit()

async def get_user_skills(user_id: int):
    async with aiosqlite.connect("skillswap.db") as db:
        cursor = await db.execute(
            "SELECT skill_name FROM skills WHERE user_id = ?",
            (user_id,)
        )
        return await cursor.fetchall()

async def search_users_by_skill(skill_name: str, current_user_id: int):
    async with aiosqlite.connect("skillswap.db") as db:
        cursor = await db.execute('''
            SELECT DISTINCT u.user_id, u.username, u.full_name
            FROM users u 
            JOIN skills s ON u.user_id = s.user_id 
            WHERE LOWER(s.skill_name) LIKE ? AND u.user_id != ?
            LIMIT 5
        ''', (f"%{skill_name.lower()}%", current_user_id))
        return await cursor.fetchall()


# Обработчики команд
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await add_user(
        user_id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name
    )

    await message.answer(
        "🤝 Добро пожаловать в SkillSwap!\n\n"
        "Я помогу найти партнеров для обмена навыками.",
        reply_markup=get_main_keyboard()
    )


@dp.message(Command("status"))
async def cmd_status(message: types.Message):
    await message.answer("✅ Бот работает на хостинге!")


@dp.message(F.text == "⬅️ Назад")
async def back_handler(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Главное меню:", reply_markup=get_main_keyboard())


# Обработчики навыков
@dp.message(F.text == "🎯 Мои навыки")
async def show_skills(message: types.Message):
    skills = await get_user_skills(message.from_user.id)

    if not skills:
        await message.answer("📭 У вас пока нет навыков.", reply_markup=get_main_keyboard())
        return

    skills_text = "🎯 Ваши навыки:\n\n"
    for i, (skill_name,) in enumerate(skills, 1):
        skills_text += f"{i}. {skill_name}\n"

    await message.answer(skills_text, reply_markup=get_main_keyboard())


@dp.message(F.text == "➕ Добавить навык")
async def add_skill_start(message: types.Message, state: FSMContext):
    await message.answer("📝 Введите название навыка:", reply_markup=get_back_keyboard())
    await state.set_state(UserStates.waiting_for_skill)


@dp.message(UserStates.waiting_for_skill)
async def process_skill(message: types.Message, state: FSMContext):
    skill_name = message.text.strip()
    await add_skill(message.from_user.id, skill_name)
    await message.answer(f"✅ Навык '{skill_name}' добавлен!", reply_markup=get_main_keyboard())
    await state.clear()


# Поиск и профиль
@dp.message(F.text == "🔍 Поиск")
async def search_start(message: types.Message, state: FSMContext):
    await message.answer("🔍 Введите навык для поиска:", reply_markup=get_back_keyboard())
    await state.set_state(UserStates.waiting_for_search)


@dp.message(UserStates.waiting_for_search)
async def process_search(message: types.Message, state: FSMContext):
    skill_name = message.text.strip()
    users = await search_users_by_skill(skill_name, message.from_user.id)

    if not users:
        await message.answer("😔 Пользователей не найдено.", reply_markup=get_main_keyboard())
        await state.clear()
        return

    search_text = f"👥 Найдены пользователи:\n\n"
    for user_id, username, full_name in users:
        user_link = f"@{username}" if username else full_name
        search_text += f"• {user_link}\n"

    await message.answer(search_text, reply_markup=get_main_keyboard())
    await state.clear()


@dp.message(F.text == "👤 Профиль")
async def show_profile(message: types.Message):
    skills = await get_user_skills(message.from_user.id)
    skills_count = len(skills)

    await message.answer(
        f"👤 Ваш профиль:\n\n"
        f"📛 Имя: {message.from_user.full_name}\n"
        f"🎯 Навыков: {skills_count}",
        reply_markup=get_main_keyboard()
    )


@dp.message(F.text == "📚 Помощь")
async def show_help(message: types.Message):
    await message.answer(
        "📚 Доступные команды:\n\n"
        "🎯 Мои навыки - показать навыки\n"
        "➕ Добавить навык - добавить новый\n"
        "🔍 Поиск - найти партнеров\n"
        "👤 Профиль - ваш профиль",
        reply_markup=get_main_keyboard()
    )


# Webhook функции
async def on_startup(bot: Bot):
    await bot.set_webhook(WEBHOOK_URL)
    await init_db()
    logger.info(f"Webhook установлен: {WEBHOOK_URL}")


async def on_shutdown(bot: Bot):
    await bot.delete_webhook()
    logger.info("Бот остановлен")


# Создание HTTP приложения
def create_app():
    app = web.Application()

    # Настройка webhook
    webhook_requests_handler = SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
    )

    # Регистрация webhook обработчика
    webhook_requests_handler.register(app, path=WEBHOOK_PATH)

    # Настройка приложения
    setup_application(app, dp, bot=bot)

    # Обработчики startup/shutdown
    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)

    return app
# Локальный запуск (для тестирования)
async def main_local():
    await init_db()
    await bot.delete_webhook()
    logger.info("Запуск в режиме polling...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    # Проверяем, запущено ли на Railway
    if os.getenv('RAILWAY_ENVIRONMENT'):
        # Запуск на хостинге через webhook
        app = create_app()
        web.run_app(app, host="0.0.0.0", port=int(os.getenv('PORT', 5000)))
    else:
        # Локальный запуск
        asyncio.run(main_local())