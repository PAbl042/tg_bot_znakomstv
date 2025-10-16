import logging
import sqlite3
import asyncio
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from config import config, is_admin, is_root_admin, get_admins, add_admin, remove_admin

# === НАСТРОЙКИ ===
BOT_TOKEN = config.BOT_TOKEN
ADMIN_IDS = config.ADMIN_IDS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# === БАЗА ДАННЫХ ===
def init_db():
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER UNIQUE,
        username TEXT,
        name TEXT,
        age INTEGER,
        gender TEXT,
        target_gender TEXT,
        city TEXT,
        bio TEXT,
        photo_id TEXT,
        profile_created BOOLEAN DEFAULT FALSE,
        is_banned BOOLEAN DEFAULT FALSE,
        is_premium BOOLEAN DEFAULT FALSE,
        is_muted BOOLEAN DEFAULT FALSE,
        premium_until TIMESTAMP,
        daily_likes INTEGER DEFAULT 0,
        last_like_date TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS likes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_user_id INTEGER,
        to_user_id INTEGER,
        liked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(from_user_id, to_user_id)
    )
    ''')
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS user_stats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        likes_given INTEGER DEFAULT 0,
        likes_received INTEGER DEFAULT 0,
        matches_count INTEGER DEFAULT 0,
        last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    conn.commit()
    conn.close()

# ===== МАШИНА СОСТОЯНИЙ =====
class Registration(StatesGroup):
    name = State()
    age = State()
    gender = State()
    target_gender = State()
    city = State()
    bio = State()
    photo = State()

class EditProfile(StatesGroup):
    name = State()
    age = State()
    gender = State()
    target_gender = State()
    city = State()
    bio = State()
    photo = State()

class AdminActions(StatesGroup):
    ban_user = State()
    unban_user = State()
    mute_user = State()
    unmute_user = State()
    add_admin = State()
    remove_admin = State()
    broadcast = State()

# === КЛАВИАТУРЫ ===
def get_main_menu_kb(user_id=None):
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="👀 Смотреть анкеты"))
    builder.add(KeyboardButton(text="❤️ Мои мэтчи"))
    builder.add(KeyboardButton(text="📊 Моя анкета"))
    builder.add(KeyboardButton(text="🏆 Статистика"))
    
    if is_admin(user_id):
        builder.add(KeyboardButton(text="👑 Админ-панель"))
    
    builder.add(KeyboardButton(text="⚙️ Настройки"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_gender_kb():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="👨 Мужской"))
    builder.add(KeyboardButton(text="👩 Женский"))
    builder.add(KeyboardButton(text="🤷 Другое"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_target_gender_kb():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="👨 Парни"))
    builder.add(KeyboardButton(text="👩 Девушки"))
    builder.add(KeyboardButton(text="👫 Все"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)

def get_settings_kb():
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="✏️ Изменить имя", callback_data="edit_name"))
    builder.add(InlineKeyboardButton(text="✏️ Изменить возраст", callback_data="edit_age"))
    builder.add(InlineKeyboardButton(text="✏️ Изменить город", callback_data="edit_city"))
    builder.add(InlineKeyboardButton(text="✏️ Изменить описание", callback_data="edit_bio"))
    builder.add(InlineKeyboardButton(text="📷 Изменить фото", callback_data="edit_photo"))
    builder.add(InlineKeyboardButton(text="🎯 Изменить поиск", callback_data="edit_search"))
    builder.add(InlineKeyboardButton(text="🗑️ Удалить анкету", callback_data="delete_profile"))
    builder.adjust(1)
    return builder.as_markup()

def get_admin_kb(user_id):
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats"))
    builder.add(InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users"))
    
    if is_root_admin(user_id):
        builder.add(InlineKeyboardButton(text="👑 Управление админами", callback_data="admin_manage"))
        builder.add(InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast"))
        builder.add(InlineKeyboardButton(text="🔇 Мут пользователей", callback_data="admin_mute"))
    
    builder.adjust(2)
    return builder.as_markup()

def get_profile_actions_kb(profile_user_id):
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="❤️ Лайк", callback_data=f"like_{profile_user_id}"))
    builder.add(InlineKeyboardButton(text="👎 Дизлайк", callback_data=f"dislike_{profile_user_id}"))
    builder.add(InlineKeyboardButton(text="🚫 Пожаловаться", callback_data=f"report_{profile_user_id}"))
    builder.adjust(2)
    return builder.as_markup()

# === ОСНОВНЫЕ КОМАНДЫ ===
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    
    # Проверяем мут
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT is_muted FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if user and user[0]:
        await message.answer("❌ Вы временно заблокированы в боте. Обратитесь к администратору.")
        conn.close()
        return
    
    if not user:
        cursor.execute(
            "INSERT OR IGNORE INTO users (user_id, username, name) VALUES (?, ?, ?)",
            (user_id, message.from_user.username, message.from_user.first_name)
        )
        cursor.execute(
            "INSERT OR IGNORE INTO user_stats (user_id) VALUES (?)",
            (user_id,)
        )
        conn.commit()
        await message.answer(
            "👋 Привет! Я бот для знакомств!\n\nКак тебя зовут?",
            reply_markup=types.ReplyKeyboardRemove()
        )
        await state.set_state(Registration.name)
    else:
        cursor.execute("SELECT profile_created FROM users WHERE user_id = ?", (user_id,))
        profile_created = cursor.fetchone()[0]
        
        if not profile_created:
            await message.answer(
                "Давай создадим твою анкету!\n\nКак тебя зовут?",
                reply_markup=types.ReplyKeyboardRemove()
            )
            await state.set_state(Registration.name)
        else:
            await message.answer("С возвращением! Что хочешь сделать?", reply_markup=get_main_menu_kb(user_id))
    
    conn.close()

# === РЕГИСТРАЦИЯ (без изменений, оставляем как было) ===
@dp.message(Registration.name)
async def process_name(message: types.Message, state: FSMContext):
    await state.update_data(name=message.text)
    await message.answer("Отлично! Сколько тебе лет?")
    await state.set_state(Registration.age)

@dp.message(Registration.age)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Пожалуйста, введи возраст цифрами:")
        return
    
    age = int(message.text)
    if age < 16 or age > 100:
        await message.answer("Возраст должен быть от 16 до 100 лет:")
        return
    
    await state.update_data(age=age)
    await message.answer("Какой у тебя пол?", reply_markup=get_gender_kb())
    await state.set_state(Registration.gender)

@dp.message(Registration.gender)
async def process_gender(message: types.Message, state: FSMContext):
    gender_map = {"👨 Мужской": "male", "👩 Женский": "female", "🤷 Другое": "other"}
    gender = gender_map.get(message.text)
    
    if not gender:
        await message.answer("Пожалуйста, выбери пол из кнопок:", reply_markup=get_gender_kb())
        return
    
    await state.update_data(gender=gender)
    await message.answer("Кого ты ищешь?", reply_markup=get_target_gender_kb())
    await state.set_state(Registration.target_gender)

@dp.message(Registration.target_gender)
async def process_target_gender(message: types.Message, state: FSMContext):
    target_map = {"👨 Парни": "male", "👩 Девушки": "female", "👫 Все": "all"}
    target_gender = target_map.get(message.text)
    
    if not target_gender:
        await message.answer("Пожалуйста, выбери из кнопок:", reply_markup=get_target_gender_kb())
        return
    
    await state.update_data(target_gender=target_gender)
    await message.answer("Из какого ты города?", reply_markup=types.ReplyKeyboardRemove())
    await state.set_state(Registration.city)

@dp.message(Registration.city)
async def process_city(message: types.Message, state: FSMContext):
    await state.update_data(city=message.text)
    await message.answer("Напиши немного о себе:")
    await state.set_state(Registration.bio)

@dp.message(Registration.bio)
async def process_bio(message: types.Message, state: FSMContext):
    await state.update_data(bio=message.text)
    await message.answer("Теперь отправь свое фото:")
    await state.set_state(Registration.photo)

@dp.message(Registration.photo, F.photo)
async def process_photo(message: types.Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    user_data = await state.get_data()
    user_id = message.from_user.id
    
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE users SET 
        name = ?, age = ?, gender = ?, target_gender = ?, city = ?, bio = ?, photo_id = ?, profile_created = TRUE
        WHERE user_id = ?
    ''', (
        user_data['name'], user_data['age'], user_data['gender'], 
        user_data['target_gender'], user_data['city'], user_data['bio'], 
        photo_id, user_id
    ))
    
    conn.commit()
    conn.close()
    
    await state.clear()
    await message.answer_photo(
        photo_id,
        caption=f"✅ Анкета создана!\n\n👤 {user_data['name']}, {user_data['age']}\n🏙️ {user_data['city']}\n📝 {user_data['bio']}",
        reply_markup=get_main_menu_kb(user_id)
    )

# === РЕДАКТИРОВАНИЕ АНКЕТЫ ===
@dp.callback_query(F.data.startswith("edit_"))
async def edit_profile_start(callback: types.CallbackQuery, state: FSMContext):
    action = callback.data
    
    if action == "edit_name":
        await callback.message.answer("✏️ Введи новое имя:")
        await state.set_state(EditProfile.name)
    
    elif action == "edit_age":
        await callback.message.answer("✏️ Введи новый возраст:")
        await state.set_state(EditProfile.age)
    
    elif action == "edit_city":
        await callback.message.answer("✏️ Введи новый город:")
        await state.set_state(EditProfile.city)
    
    elif action == "edit_bio":
        await callback.message.answer("✏️ Введи новое описание:")
        await state.set_state(EditProfile.bio)
    
    elif action == "edit_photo":
        await callback.message.answer("📷 Отправь новое фото:")
        await state.set_state(EditProfile.photo)
    
    elif action == "edit_search":
        await callback.message.answer("🎯 Выбери новый пол для поиска:", reply_markup=get_target_gender_kb())
        await state.set_state(EditProfile.target_gender)
    
    await callback.answer()

@dp.message(EditProfile.name)
async def edit_name_process(message: types.Message, state: FSMContext):
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET name = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Имя обновлено!")
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.message(EditProfile.age)
async def edit_age_process(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("❌ Введи возраст цифрами:")
        return
    
    age = int(message.text)
    if age < 16 or age > 100:
        await message.answer("❌ Возраст должен быть от 16 до 100 лет:")
        return
    
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET age = ? WHERE user_id = ?", (age, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Возраст обновлен!")
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.message(EditProfile.city)
async def edit_city_process(message: types.Message, state: FSMContext):
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET city = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Город обновлен!")
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.message(EditProfile.bio)
async def edit_bio_process(message: types.Message, state: FSMContext):
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET bio = ? WHERE user_id = ?", (message.text, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Описание обновлено!")
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.message(EditProfile.photo, F.photo)
async def edit_photo_process(message: types.Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET photo_id = ? WHERE user_id = ?", (photo_id, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Фото обновлено!")
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.message(EditProfile.target_gender)
async def edit_target_gender_process(message: types.Message, state: FSMContext):
    target_map = {"👨 Парни": "male", "👩 Девушки": "female", "👫 Все": "all"}
    target_gender = target_map.get(message.text)
    
    if not target_gender:
        await message.answer("❌ Выбери из кнопок:", reply_markup=get_target_gender_kb())
        return
    
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET target_gender = ? WHERE user_id = ?", (target_gender, message.from_user.id))
    conn.commit()
    conn.close()
    await message.answer("✅ Настройки поиска обновлены!", reply_markup=types.ReplyKeyboardRemove())
    await state.clear()
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ
    await message.answer("Что хочешь сделать дальше?", reply_markup=get_main_menu_kb(message.from_user.id))

@dp.callback_query(F.data == "delete_profile")
async def delete_profile(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET profile_created = FALSE WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    await callback.message.answer("🗑️ Анкета удалена! Используй /start чтобы создать новую")
    # ПОКАЗЫВАЕМ ГЛАВНОЕ МЕНЮ ПОСЛЕ УДАЛЕНИЯ
    await callback.message.answer("Что хочешь сделать?", reply_markup=get_main_menu_kb(user_id))
    await callback.answer()

# === ОСНОВНЫЕ ФУНКЦИИ ===
@dp.message(F.text == "📊 Моя анкета")
async def show_my_profile(message: types.Message):
    user_id = message.from_user.id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    profile = cursor.fetchone()
    
    if not profile or not profile[10]:
        await message.answer("❌ Анкета не создана. Используй /start")
        conn.close()
        return
    
    gender_text = {"male": "👨 Мужской", "female": "👩 Женский", "other": "🤷 Другое"}
    target_text = {"male": "👨 Парни", "female": "👩 Девушки", "all": "👫 Все"}
    
    profile_text = (
        f"👤 <b>Твоя анкета</b>\n\n"
        f"📝 <b>Имя:</b> {profile[3]}\n"
        f"🎂 <b>Возраст:</b> {profile[4]}\n"
        f"⚧️ <b>Пол:</b> {gender_text.get(profile[5], profile[5])}\n"
        f"💞 <b>Ищу:</b> {target_text.get(profile[6], profile[6])}\n"
        f"🏙️ <b>Город:</b> {profile[7]}\n"
        f"📖 <b>О себе:</b> {profile[8]}"
    )
    
    await message.answer_photo(profile[9], caption=profile_text, parse_mode="HTML", reply_markup=get_settings_kb())
    conn.close()

@dp.message(F.text == "🏆 Статистика")
async def show_stats(message: types.Message):
    user_id = message.from_user.id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT likes_given, likes_received, matches_count 
        FROM user_stats WHERE user_id = ?
    ''', (user_id,))
    stats = cursor.fetchone()
    
    cursor.execute("SELECT COUNT(*) FROM likes WHERE from_user_id = ?", (user_id,))
    total_likes = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT COUNT(*) FROM likes l1 
        INNER JOIN likes l2 ON l1.from_user_id = l2.to_user_id AND l1.to_user_id = l2.from_user_id 
        WHERE l1.from_user_id = ?
    ''', (user_id,))
    total_matches = cursor.fetchone()[0]
    
    conn.close()
    
    if stats:
        likes_given, likes_received, matches_count = stats
        stats_text = (
            f"🏆 <b>Твоя статистика</b>\n\n"
            f"❤️ <b>Лайки:</b>\n"
            f"• Отправлено: {likes_given}\n"
            f"• Получено: {likes_received}\n\n"
            f"💕 <b>Мэтчи:</b>\n"
            f"• Всего: {matches_count}\n\n"
            f"📈 <b>Общее:</b>\n"
            f"• Всего лайков: {total_likes}\n"
            f"• Взаимных симпатий: {total_matches}"
        )
    else:
        stats_text = "📊 Статистика пока недоступна"
    
    await message.answer(stats_text, parse_mode="HTML")

@dp.message(F.text == "⚙️ Настройки")
async def show_settings(message: types.Message):
    await message.answer("⚙️ <b>Настройки профиля</b>", parse_mode="HTML", reply_markup=get_settings_kb())

@dp.message(F.text == "👀 Смотреть анкеты")
async def show_profiles(message: types.Message):
    user_id = message.from_user.id
    
    # Проверяем мут
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT is_muted FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if user and user[0]:
        await message.answer("❌ Вы временно заблокированы в боте.")
        conn.close()
        return
    
    cursor.execute("SELECT profile_created FROM users WHERE user_id = ?", (user_id,))
    user_profile = cursor.fetchone()
    
    if not user_profile or not user_profile[0]:
        await message.answer("❌ Сначала создай анкету через /start")
        conn.close()
        return
    
    cursor.execute("SELECT target_gender FROM users WHERE user_id = ?", (user_id,))
    user_settings = cursor.fetchone()
    
    if not user_settings:
        await message.answer("❌ Ошибка настроек. Используй /start")
        conn.close()
        return
    
    target_gender = user_settings[0]
    
    query = """
        SELECT u.* FROM users u
        WHERE u.user_id != ? 
        AND u.profile_created = TRUE
        AND u.is_banned = FALSE
        AND u.is_muted = FALSE
        AND u.user_id NOT IN (SELECT to_user_id FROM likes WHERE from_user_id = ?)
    """
    params = [user_id, user_id]
    
    if target_gender != "all":
        query += " AND u.gender = ?"
        params.append(target_gender)
    
    query += " ORDER BY RANDOM() LIMIT 1"
    cursor.execute(query, params)
    profile = cursor.fetchone()
    
    if not profile:
        await message.answer("😔 Пока нет подходящих анкет. Попробуй позже!")
        conn.close()
        return
    
    gender_emoji = {"male": "👨", "female": "👩", "other": "🤷"}
    profile_text = (
        f"{gender_emoji.get(profile[5], '👤')} <b>{profile[3]}, {profile[4]}</b>\n"
        f"🏙️ {profile[7]}\n"
        f"📝 {profile[8]}"
    )
    
    await message.answer_photo(
        profile[9],
        caption=profile_text,
        parse_mode="HTML",
        reply_markup=get_profile_actions_kb(profile[1])
    )
    conn.close()

@dp.callback_query(F.data.startswith("like_"))
async def process_like(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    target_user_id = int(callback.data.split("_")[1])
    
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    
    # Обновляем статистику
    cursor.execute(
        "UPDATE user_stats SET likes_given = likes_given + 1, last_active = CURRENT_TIMESTAMP WHERE user_id = ?",
        (user_id,)
    )
    cursor.execute(
        "UPDATE user_stats SET likes_received = likes_received + 1 WHERE user_id = ?",
        (target_user_id,)
    )
    
    cursor.execute(
        "INSERT OR IGNORE INTO likes (from_user_id, to_user_id) VALUES (?, ?)",
        (user_id, target_user_id)
    )
    
    # Проверяем взаимный лайк
    cursor.execute(
        "SELECT 1 FROM likes WHERE from_user_id = ? AND to_user_id = ?",
        (target_user_id, user_id)
    )
    is_match = cursor.fetchone()
    
    if is_match:
        cursor.execute("SELECT name, username FROM users WHERE user_id = ?", (target_user_id,))
        target_user = cursor.fetchone()
        cursor.execute("SELECT name, username FROM users WHERE user_id = ?", (user_id,))
        current_user = cursor.fetchone()
        
        if target_user and current_user:
            target_name, target_username = target_user
            current_name, current_username = current_user
            
            # Обновляем статистику мэтчей
            cursor.execute(
                "UPDATE user_stats SET matches_count = matches_count + 1 WHERE user_id IN (?, ?)",
                (user_id, target_user_id)
            )
            
            match_text = f"🎉 <b>У вас взаимная симпатия!</b>\n\nВы понравились друг другу с <b>{target_name}</b>\n\n"
            match_text += f"💬 Напиши первым: @{target_username}" if target_username else "💬 К сожалению, username не указан"
            
            match_text_target = f"🎉 <b>У вас взаимная симпатия!</b>\n\nВы понравились друг другу с <b>{current_name}</b>\n\n"
            match_text_target += f"💬 Напиши первым: @{current_username}" if current_username else "💬 К сожалению, username не указан"
            
            await callback.message.answer(match_text, parse_mode="HTML")
            try:
                await bot.send_message(target_user_id, match_text_target, parse_mode="HTML")
            except:
                pass
            
            await callback.answer("🎉 У вас мэтч!")
    
    conn.commit()
    conn.close()
    await show_profiles(callback.message)

@dp.callback_query(F.data.startswith("dislike_"))
async def process_dislike(callback: types.CallbackQuery):
    await callback.answer("👎 Пропущено")
    await show_profiles(callback.message)

@dp.message(F.text == "❤️ Мои мэтчи")
async def show_matches(message: types.Message):
    user_id = message.from_user.id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT u.user_id, u.name, u.age, u.city, u.photo_id, u.username
        FROM users u
        WHERE u.user_id IN (
            SELECT l1.from_user_id 
            FROM likes l1
            INNER JOIN likes l2 ON l1.from_user_id = l2.to_user_id AND l1.to_user_id = l2.from_user_id
            WHERE l1.to_user_id = ?
        )
    ''', (user_id,))
    
    matches = cursor.fetchall()
    conn.close()
    
    if not matches:
        await message.answer("😔 У тебя пока нет мэтчей. Ставь больше лайков!", parse_mode="HTML")
        return
    
    await message.answer(f"💕 <b>Твои мэтчи ({len(matches)}):</b>", parse_mode="HTML")
    
    for match in matches:
        match_user_id, name, age, city, photo_id, username = match
        match_text = f"❤️ <b>{name}, {age}</b>\n🏙️ {city}\n"
        match_text += f"💬 @{username}" if username else "💬 Username не указан"
        
        try:
            await message.answer_photo(photo_id, caption=match_text, parse_mode="HTML")
        except:
            await message.answer(match_text, parse_mode="HTML")

@dp.callback_query(F.data == "delete_profile")
async def delete_profile(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET profile_created = FALSE WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    await callback.message.answer("🗑️ Анкета удалена! Используй /start чтобы создать новую")
    await callback.answer()

# === АДМИН-ПАНЕЛЬ ===
@dp.message(F.text == "👑 Админ-панель")
async def admin_panel(message: types.Message):
    if not is_admin(message.from_user.id):
        await message.answer("❌ Доступ запрещен")
        return
    
    try:
        conn = sqlite3.connect('dating.db')
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE profile_created = TRUE")
        active_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_banned = TRUE")
        banned_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_muted = TRUE")
        muted_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM likes")
        total_likes = cursor.fetchone()[0]
        
        conn.close()
        
        stats_text = (
            f"👑 <b>Админ-панель</b>\n\n"
            f"📊 <b>Статистика:</b>\n"
            f"• 👥 Всего пользователей: {total_users}\n"
            f"• ✅ Активных анкет: {active_users}\n"
            f"• 🚷 Забанено: {banned_users}\n"
            f"• 🔇 В муте: {muted_users}\n"
            f"• ❤️ Всего лайков: {total_likes}"
        )
        
        await message.answer(stats_text, parse_mode="HTML", reply_markup=get_admin_kb(message.from_user.id))
        
    except Exception as e:
        await message.answer(f"❌ Ошибка: {str(e)}")

@dp.callback_query(F.data == "admin_stats")
async def admin_stats(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    try:
        conn = sqlite3.connect('dating.db')
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE DATE(created_at) = DATE('now')")
        new_today = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM likes WHERE DATE(liked_at) = DATE('now')")
        likes_today = cursor.fetchone()[0]
        
        cursor.execute('''
            SELECT COUNT(*) FROM likes l1 
            INNER JOIN likes l2 ON l1.from_user_id = l2.to_user_id AND l1.to_user_id = l2.from_user_id 
            WHERE DATE(l1.liked_at) = DATE('now')
        ''')
        matches_today = cursor.fetchone()[0]
        
        conn.close()
        
        stats_text = (
            f"📊 <b>Статистика за сегодня</b>\n\n"
            f"🆕 Новых пользователей: {new_today}\n"
            f"❤️ Лайков: {likes_today}\n"
            f"💕 Мэтчей: {matches_today}"
        )
        
        await callback.message.edit_text(stats_text, parse_mode="HTML", reply_markup=get_admin_kb(callback.from_user.id))
        
    except Exception as e:
        await callback.message.edit_text("❌ Ошибка при загрузке статистики")
    
    await callback.answer()

@dp.callback_query(F.data == "admin_users")
async def admin_users(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    try:
        conn = sqlite3.connect('dating.db')
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE profile_created = TRUE")
        active_users = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_banned = TRUE")
        banned_users = cursor.fetchone()[0]
        
        conn.close()
        
        users_text = (
            f"👥 <b>Управление пользователями</b>\n\n"
            f"📊 Статистика:\n"
            f"• Всего: {total_users}\n"
            f"• Активных: {active_users}\n"
            f"• Забанено: {banned_users}"
        )
        
        users_kb = InlineKeyboardBuilder()
        users_kb.add(InlineKeyboardButton(text="🚷 Забанить", callback_data="admin_ban_user"))
        users_kb.add(InlineKeyboardButton(text="✅ Разбанить", callback_data="admin_unban_user"))
        users_kb.add(InlineKeyboardButton(text="🔇 Замутить", callback_data="admin_mute_user"))
        users_kb.add(InlineKeyboardButton(text="🔊 Размутить", callback_data="admin_unmute_user"))
        users_kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_back_to_main"))
        users_kb.adjust(2)
        
        await callback.message.edit_text(users_text, parse_mode="HTML", reply_markup=users_kb.as_markup())
        
    except Exception as e:
        await callback.message.edit_text("❌ Ошибка при загрузке данных")
    
    await callback.answer()

@dp.callback_query(F.data == "admin_ban_user")
async def admin_ban_user_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    await callback.message.answer("🔨 Введи ID пользователя для бана:")
    await state.set_state(AdminActions.ban_user)
    await callback.answer()

@dp.message(AdminActions.ban_user)
async def admin_ban_user_process(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Введи корректный ID:")
        return
    
    user_id = int(message.text)
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if not user:
        await message.answer("❌ Пользователь не найден")
    else:
        cursor.execute("UPDATE users SET is_banned = TRUE WHERE user_id = ?", (user_id,))
        conn.commit()
        await message.answer(f"✅ Пользователь {user[0]} забанен")
    
    conn.close()
    await state.clear()

@dp.callback_query(F.data == "admin_unban_user")
async def admin_unban_user_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    await callback.message.answer("🔓 Введи ID пользователя для разбана:")
    await state.set_state(AdminActions.unban_user)
    await callback.answer()

@dp.message(AdminActions.unban_user)
async def admin_unban_user_process(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Введи корректный ID:")
        return
    
    user_id = int(message.text)
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if not user:
        await message.answer("❌ Пользователь не найден")
    else:
        cursor.execute("UPDATE users SET is_banned = FALSE WHERE user_id = ?", (user_id,))
        conn.commit()
        await message.answer(f"✅ Пользователь {user[0]} разбанен")
    
    conn.close()
    await state.clear()

@dp.callback_query(F.data == "admin_mute_user")
async def admin_mute_user_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    await callback.message.answer("🔇 Введи ID пользователя для мута:")
    await state.set_state(AdminActions.mute_user)
    await callback.answer()

@dp.message(AdminActions.mute_user)
async def admin_mute_user_process(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Введи корректный ID:")
        return
    
    user_id = int(message.text)
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if not user:
        await message.answer("❌ Пользователь не найден")
    else:
        cursor.execute("UPDATE users SET is_muted = TRUE WHERE user_id = ?", (user_id,))
        conn.commit()
        await message.answer(f"✅ Пользователь {user[0]} замучен")
    
    conn.close()
    await state.clear()

@dp.callback_query(F.data == "admin_unmute_user")
async def admin_unmute_user_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    await callback.message.answer("🔊 Введи ID пользователя для размута:")
    await state.set_state(AdminActions.unmute_user)
    await callback.answer()

@dp.message(AdminActions.unmute_user)
async def admin_unmute_user_process(message: types.Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Введи корректный ID:")
        return
    
    user_id = int(message.text)
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM users WHERE user_id = ?", (user_id,))
    user = cursor.fetchone()
    
    if not user:
        await message.answer("❌ Пользователь не найден")
    else:
        cursor.execute("UPDATE users SET is_muted = FALSE WHERE user_id = ?", (user_id,))
        conn.commit()
        await message.answer(f"✅ Пользователь {user[0]} размучен")
    
    conn.close()
    await state.clear()

@dp.callback_query(F.data == "admin_manage")
async def admin_manage(callback: types.CallbackQuery):
    if not is_root_admin(callback.from_user.id):
        await callback.answer("❌ Недостаточно прав")
        return
    
    admins = get_admins()
    admins_text = "👑 <b>Управление администраторами</b>\n\n<b>Текущие админы:</b>\n"
    
    for i, admin_id in enumerate(admins, 1):
        try:
            user = await bot.get_chat(admin_id)
            root_badge = " 👑" if admin_id == callback.from_user.id else ""
            admins_text += f"{i}. {user.first_name} (@{user.username or 'нет'}){root_badge}\n"
        except:
            root_badge = " 👑" if admin_id == callback.from_user.id else ""
            admins_text += f"{i}. ID: {admin_id}{root_badge}\n"
    
    admin_kb = InlineKeyboardBuilder()
    admin_kb.add(InlineKeyboardButton(text="➕ Добавить админа", callback_data="admin_add"))
    admin_kb.add(InlineKeyboardButton(text="➖ Удалить админа", callback_data="admin_remove_select"))
    admin_kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_back_to_main"))
    admin_kb.adjust(1)
    
    await callback.message.edit_text(admins_text, parse_mode="HTML", reply_markup=admin_kb.as_markup())
    await callback.answer()

@dp.callback_query(F.data == "admin_add")
async def admin_add_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_root_admin(callback.from_user.id):
        await callback.answer("❌ Недостаточно прав")
        return
    
    await callback.message.answer("👤 Введи ID пользователя для добавления в админы:")
    await state.set_state(AdminActions.add_admin)
    await callback.answer()

@dp.message(AdminActions.add_admin)
async def admin_add_process(message: types.Message, state: FSMContext):
    if not is_root_admin(message.from_user.id):
        return
    
    if not message.text.isdigit():
        await message.answer("❌ Введи корректный ID:")
        return
    
    user_id = int(message.text)
    
    try:
        user = await bot.get_chat(user_id)
        if add_admin(user_id):
            await message.answer(f"✅ {user.first_name} добавлен в админы")
        else:
            await message.answer("❌ Пользователь уже админ")
    except:
        await message.answer("❌ Пользователь не найден")
    
    await state.clear()

@dp.callback_query(F.data == "admin_remove_select")
async def admin_remove_select(callback: types.CallbackQuery):
    if not is_root_admin(callback.from_user.id):
        await callback.answer("❌ Недостаточно прав")
        return
    
    admins = get_admins()
    removable_admins = [aid for aid in admins if aid != callback.from_user.id]
    
    if not removable_admins:
        await callback.answer("❌ Нет админов для удаления")
        return
    
    remove_kb = InlineKeyboardBuilder()
    for admin_id in removable_admins:
        try:
            user = await bot.get_chat(admin_id)
            remove_kb.add(InlineKeyboardButton(text=f"➖ {user.first_name}", callback_data=f"remove_admin_{admin_id}"))
        except:
            remove_kb.add(InlineKeyboardButton(text=f"➖ ID: {admin_id}", callback_data=f"remove_admin_{admin_id}"))
    
    remove_kb.add(InlineKeyboardButton(text="🔙 Назад", callback_data="admin_manage"))
    remove_kb.adjust(1)
    
    await callback.message.edit_text("👑 Выбери админа для удаления:", reply_markup=remove_kb.as_markup())
    await callback.answer()

@dp.callback_query(F.data.startswith("remove_admin_"))
async def remove_admin_process(callback: types.CallbackQuery):
    if not is_root_admin(callback.from_user.id):
        await callback.answer("❌ Недостаточно прав")
        return
    
    admin_id = int(callback.data.split("_")[2])
    
    try:
        user = await bot.get_chat(admin_id)
        user_info = user.first_name
    except:
        user_info = f"ID: {admin_id}"
    
    if remove_admin(admin_id):
        await callback.message.edit_text(f"✅ Админ {user_info} удален", reply_markup=get_admin_kb(callback.from_user.id))
    else:
        await callback.message.edit_text("❌ Ошибка при удалении")
    
    await callback.answer()

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_root_admin(callback.from_user.id):
        await callback.answer("❌ Недостаточно прав")
        return
    
    await callback.message.answer("📢 Введи сообщение для рассылки:")
    await state.set_state(AdminActions.broadcast)
    await callback.answer()

@dp.message(AdminActions.broadcast)
async def admin_broadcast_process(message: types.Message, state: FSMContext):
    if not is_root_admin(message.from_user.id):
        return
    
    conn = sqlite3.connect('dating.db')
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM users WHERE is_banned = FALSE AND is_muted = FALSE")
    users = [row[0] for row in cursor.fetchall()]
    conn.close()
    
    success = 0
    for user_id in users:
        try:
            await bot.send_message(user_id, f"📢 Рассылка от администратора:\n\n{message.text}")
            success += 1
        except:
            continue
    
    await message.answer(f"✅ Рассылка отправлена {success} пользователям")
    await state.clear()

@dp.callback_query(F.data == "admin_back_to_main")
async def admin_back_to_main(callback: types.CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("❌ Доступ запрещен")
        return
    
    await admin_panel(types.Message(chat=callback.message.chat, message_id=callback.message.message_id, from_user=callback.from_user))
    await callback.answer()

@dp.message(Command("cancel"))
async def cancel_handler(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        return
    
    await state.clear()
    await message.answer("✅ Действие отменено", reply_markup=get_main_menu_kb(message.from_user.id))

# === ЗАПУСК ===
async def main():
    init_db()
    logger.info("=== БОТ ЗАПУЩЕН ===")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())