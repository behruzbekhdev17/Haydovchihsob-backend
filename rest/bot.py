import asyncio
import logging
import os
import sqlite3
from datetime import datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("autobot")

BOT_TOKEN = os.getenv("BOT_TOKEN")
DB_PATH = os.getenv("DB_PATH", "bot.db")

router = Router()


# ---------------------------------------------------------------- DATABASE
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                tg_id      INTEGER PRIMARY KEY,
                full_name  TEXT,
                phone      TEXT NOT NULL,
                account_no TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS cars (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_id    INTEGER NOT NULL,
                name     TEXT NOT NULL,
                plate    TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                car_id     INTEGER NOT NULL,
                text       TEXT NOT NULL,
                mileage    INTEGER,
                created_at TEXT NOT NULL
            );
            """
        )


def get_user(tg_id: int):
    with db() as c:
        return c.execute("SELECT * FROM users WHERE tg_id=?", (tg_id,)).fetchone()


def create_user(tg_id: int, full_name: str, phone: str):
    account_no = f"AUTO-{tg_id % 1_000_000:06d}"
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO users VALUES (?,?,?,?,?)",
            (tg_id, full_name, phone, account_no, datetime.now().isoformat(timespec="seconds")),
        )
    return account_no


def get_cars(tg_id: int):
    with db() as c:
        return c.execute("SELECT * FROM cars WHERE tg_id=?", (tg_id,)).fetchall()


# ---------------------------------------------------------------- KEYBOARDS
BTN_ADD_CAR = "🚗 Mashina qo'shish"
BTN_ADD_HIST = "📝 Tarix yozish"
BTN_VIEW_HIST = "📜 Tarixni ko'rish"
BTN_ACCOUNT = "👤 Akkauntim"


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_ADD_HIST), KeyboardButton(text=BTN_VIEW_HIST)],
            [KeyboardButton(text=BTN_ADD_CAR), KeyboardButton(text=BTN_ACCOUNT)],
        ],
        resize_keyboard=True,
    )


def register_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📝 Ro'yxatdan o'tish", callback_data="register")]]
    )


def contact_kb():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Raqamni tasdiqlash", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def cars_kb(cars, prefix):
    rows = [
        [InlineKeyboardButton(text=f"{c['name']} ({c['plate']})", callback_data=f"{prefix}:{c['id']}")]
        for c in cars
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------- STATES
class AddCar(StatesGroup):
    name = State()
    plate = State()


class AddHistory(StatesGroup):
    text = State()
    mileage = State()


# ---------------------------------------------------------------- /start
@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    user = get_user(message.from_user.id)
    if user:
        await message.answer(
            f"Xush kelibsiz, {message.from_user.full_name}! 👋\nKerakli bo'limni tanlang:",
            reply_markup=main_menu(),
        )
    else:
        await message.answer(
            "Assalomu alaykum! 👋\nBotdan foydalanish uchun avval ro'yxatdan o'ting.",
            reply_markup=register_kb(),
        )


# ---------------------------------------------------------------- REGISTRATION
@router.callback_query(F.data == "register")
async def register_pressed(call: CallbackQuery):
    if get_user(call.from_user.id):
        await call.answer("Siz allaqachon ro'yxatdan o'tgansiz", show_alert=True)
        return
    await call.message.answer(
        "Raqamingizni tasdiqlash uchun quyidagi tugmani bosing 👇",
        reply_markup=contact_kb(),
    )
    await call.answer()


@router.message(F.contact)
async def got_contact(message: Message):
    contact = message.contact
    # faqat o'z raqamini yuborishi mumkin
    if contact.user_id != message.from_user.id:
        await message.answer(
            "❌ Iltimos, faqat o'zingizning raqamingizni tugma orqali yuboring.",
            reply_markup=contact_kb(),
        )
        return
    phone = contact.phone_number
    if not phone.startswith("+"):
        phone = "+" + phone
    account_no = create_user(message.from_user.id, message.from_user.full_name, phone)
    await message.answer(
        "✅ Raqamingiz tasdiqlandi!\n\n"
        f"👤 Akkauntingiz yaratildi\n"
        f"🆔 Akkaunt raqami: <b>{account_no}</b>\n"
        f"📱 Telefon: <b>{phone}</b>",
        parse_mode="HTML",
        reply_markup=main_menu(),
    )


# ---------------------------------------------------------------- GUARD
async def require_user(message: Message) -> bool:
    if get_user(message.from_user.id):
        return True
    await message.answer("Avval ro'yxatdan o'ting 👇", reply_markup=register_kb())
    return False


# ---------------------------------------------------------------- ACCOUNT
@router.message(F.text == BTN_ACCOUNT)
async def account(message: Message):
    if not await require_user(message):
        return
    u = get_user(message.from_user.id)
    cars = get_cars(message.from_user.id)
    await message.answer(
        f"👤 <b>{u['full_name']}</b>\n"
        f"🆔 {u['account_no']}\n"
        f"📱 {u['phone']}\n"
        f"🚗 Mashinalar soni: {len(cars)}\n"
        f"📅 Ro'yxatdan o'tgan: {u['created_at'].replace('T', ' ')}",
        parse_mode="HTML",
    )


# ---------------------------------------------------------------- ADD CAR
@router.message(F.text == BTN_ADD_CAR)
async def add_car(message: Message, state: FSMContext):
    if not await require_user(message):
        return
    await state.set_state(AddCar.name)
    await message.answer("Mashina nomini kiriting (masalan: Chevrolet Cobalt):", reply_markup=ReplyKeyboardRemove())


@router.message(AddCar.name, F.text)
async def car_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text.strip())
    await state.set_state(AddCar.plate)
    await message.answer("Davlat raqamini kiriting (masalan: 01 A 123 BC):")


@router.message(AddCar.plate, F.text)
async def car_plate(message: Message, state: FSMContext):
    data = await state.get_data()
    with db() as c:
        c.execute(
            "INSERT INTO cars (tg_id, name, plate) VALUES (?,?,?)",
            (message.from_user.id, data["name"], message.text.strip().upper()),
        )
    await state.clear()
    await message.answer("✅ Mashina qo'shildi!", reply_markup=main_menu())


# ---------------------------------------------------------------- ADD HISTORY
@router.message(F.text == BTN_ADD_HIST)
async def add_history(message: Message, state: FSMContext):
    if not await require_user(message):
        return
    await state.clear()
    cars = get_cars(message.from_user.id)
    if not cars:
        await message.answer("Avval mashina qo'shing: «🚗 Mashina qo'shish» tugmasini bosing.")
        return
    await message.answer("Qaysi mashinaga tarix yozamiz?", reply_markup=cars_kb(cars, "hcar"))


@router.callback_query(F.data.startswith("hcar:"))
async def history_car_chosen(call: CallbackQuery, state: FSMContext):
    car_id = int(call.data.split(":")[1])
    await state.update_data(car_id=car_id)
    await state.set_state(AddHistory.text)
    await call.message.answer(
        "Nima ish qilindi? Yozing (masalan: Moy almashtirildi, tormoz kolodkalari yangilandi):"
    )
    await call.answer()


@router.message(AddHistory.text, F.text)
async def history_text(message: Message, state: FSMContext):
    await state.update_data(text=message.text.strip())
    await state.set_state(AddHistory.mileage)
    await message.answer("Probeg necha km? (raqam yozing, yoki 0 — bilmasangiz):")


@router.message(AddHistory.mileage, F.text)
async def history_mileage(message: Message, state: FSMContext):
    digits = "".join(ch for ch in message.text if ch.isdigit())
    if not digits:
        await message.answer("Iltimos, faqat raqam kiriting.")
        return
    data = await state.get_data()
    mileage = int(digits) or None
    with db() as c:
        c.execute(
            "INSERT INTO history (car_id, text, mileage, created_at) VALUES (?,?,?,?)",
            (data["car_id"], data["text"], mileage, datetime.now().strftime("%Y-%m-%d %H:%M")),
        )
    await state.clear()
    await message.answer("✅ Tarix yozildi!", reply_markup=main_menu())


# ---------------------------------------------------------------- VIEW HISTORY
@router.message(F.text == BTN_VIEW_HIST)
async def view_history(message: Message, state: FSMContext):
    if not await require_user(message):
        return
    await state.clear()
    cars = get_cars(message.from_user.id)
    if not cars:
        await message.answer("Sizda hali mashina yo'q. «🚗 Mashina qo'shish» ni bosing.")
        return
    await message.answer("Qaysi mashina tarixi?", reply_markup=cars_kb(cars, "vcar"))


@router.callback_query(F.data.startswith("vcar:"))
async def show_history(call: CallbackQuery):
    car_id = int(call.data.split(":")[1])
    with db() as c:
        car = c.execute(
            "SELECT * FROM cars WHERE id=? AND tg_id=?", (car_id, call.from_user.id)
        ).fetchone()
        rows = c.execute(
            "SELECT * FROM history WHERE car_id=? ORDER BY id DESC LIMIT 15", (car_id,)
        ).fetchall()
    if not car:
        await call.answer("Mashina topilmadi", show_alert=True)
        return
    if not rows:
        await call.message.answer(f"🚗 {car['name']} ({car['plate']})\n\nTarix hali bo'sh.")
    else:
        lines = [f"🚗 <b>{car['name']}</b> ({car['plate']})\n"]
        for r in rows:
            km = f" — {r['mileage']:,} km".replace(",", " ") if r["mileage"] else ""
            lines.append(f"📅 {r['created_at']}{km}\n🔧 {r['text']}\n")
        await call.message.answer("\n".join(lines), parse_mode="HTML")
    await call.answer()


# ---------------------------------------------------------------- ERRORS
@router.errors()
async def on_error(event: ErrorEvent):
    # Xatoni konsolga to'liq chiqaramiz, foydalanuvchiga esa qisqa xabar
    log.exception("Xatolik: %s", event.exception)
    update = event.update
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        await msg.answer("Xatolik yuz berdi, birozdan keyin qayta urinib ko'ring.")


# ---------------------------------------------------------------- RUN
async def main():
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylga BOT_TOKEN=... yozing.")
    init_db()
    bot = Bot(BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())