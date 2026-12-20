import logging
import re
import secrets
import string
import threading
from datetime import date, datetime
from functools import wraps
from time import sleep, time
from types import SimpleNamespace

import telebot
from telebot import apihelper, types

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import close_old_connections, transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from core import nlp, services, stt
from core.models import DocumentReminder, Driver, ServicePart

# Telegram bilan ulanish uzilib qolmasligi uchun sessiya muddati
apihelper.SESSION_TIME_TO_LIVE = 5 * 60

log = logging.getLogger(__name__)
User = get_user_model()

if not settings.TELEGRAM_BOT_TOKEN:
    raise SystemExit("TELEGRAM_BOT_TOKEN topilmadi. Muhit o'zgaruvchisiga yozing: set TELEGRAM_BOT_TOKEN=<BotFather tokeni>")

# threaded=False: xabarlar ketma-ket qayta ishlanadi, Django bazasi bilan muammo bo'lmaydi
bot = telebot.TeleBot(settings.TELEGRAM_BOT_TOKEN, threaded=False)

BTN_REGISTER = "📝 Ro'yxatdan o'tish"
BTN_CONTACT = "📱 Raqamni yuborish"
BTN_TAKSI = "🚕 Taksi"
BTN_BENZIN = "⛽ Benzin"
BTN_GAZ = "🔥 Gaz"
BTN_MOY = "🛢 Moy"
BTN_WASH = "🚿 Mashina yuvish"
BTN_REPAIR = "🔧 Ta'mirlash"
BTN_FOOD = "🍽 Ovqat"
BTN_PARKING = "🅿️ Parkovka"
BTN_TOLL = "🛣 To'lovli yo'l"
BTN_PARTS = "⚙️ Ehtiyot qismlar"
BTN_START = "🚗 Yo'lni boshlash"
BTN_FINISH = "🏁 Yo'lni tugatish"
BTN_TODAY = "📊 Bugungi hisob"
BTN_HISTORY = "📜 Mashina tarixi"
BTN_CARS = "🚘 Mashinalarim"
BTN_PASS = "🔑 Yangi parol"
BTN_REMIND = "🔔 Eslatmalar"
BTN_SERVICE = "🛠 Almashtirdim"

RECORD_BUTTONS = {
    BTN_TAKSI: 'taksi',
    BTN_BENZIN: 'benzin',
    BTN_GAZ: 'gaz',
    BTN_MOY: 'moy',
    BTN_WASH: 'wash',
    BTN_REPAIR: 'repair',
    BTN_FOOD: 'food',
    BTN_PARKING: 'parking',
    BTN_TOLL: 'toll',
    BTN_PARTS: 'parts',
}
LABELS = {
    'taksi': 'Taksi', 'benzin': 'Benzin', 'gaz': 'Gaz', 'moy': 'Moy',
    'wash': 'Mashina yuvish', 'repair': "Ta'mirlash", 'food': 'Ovqat',
    'parking': 'Parkovka', 'toll': "To'lovli yo'l", 'parts': 'Ehtiyot qismlar',
}
ICONS = {
    'taksi': '🚕', 'benzin': '⛽', 'gaz': '🔥', 'moy': '🛢',
    'wash': '🚿', 'repair': '🔧', 'food': '🍽',
    'parking': '🅿️', 'toll': '🛣', 'parts': '⚙️',
}
MENU = set(RECORD_BUTTONS) | {
    BTN_START, BTN_FINISH, BTN_TODAY, BTN_HISTORY, BTN_CARS, BTN_PASS, BTN_REMIND, BTN_SERVICE,
}

EXAMPLE = "Masalan: «Cobaltga benzin quydim 20 ming», «mashina yuvishga 30 ming», «ovqatga 50 ming» yoki «taksidan 100 ming daromad»"


# ---------------------------------------------------------------- yordamchilar
def safe(fn):
    """Har xabarda baza ulanishini yangilaydi va xatoni ushlaydi."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        close_old_connections()
        try:
            return fn(*args, **kwargs)
        except services.ServiceError as e:
            chat_id = _chat_id(args[0] if args else None)
            if chat_id:
                bot.send_message(chat_id, f'⚠️ {e}')
        except Exception:
            log.exception('Bot xatosi')
            chat_id = _chat_id(args[0] if args else None)
            if chat_id:
                bot.send_message(chat_id, "Xatolik yuz berdi, birozdan keyin qayta urinib ko'ring.")

    return wrapper


def _chat_id(obj):
    chat = getattr(obj, 'chat', None) or getattr(getattr(obj, 'message', None), 'chat', None)
    return chat.id if chat else None


def fmt(n):
    return f'{n:,}'.replace(',', ' ')


def money(n):
    return ('−' if n < 0 else '') + fmt(abs(n))


def gen_password(length=8):
    alphabet = ''.join(c for c in string.ascii_letters + string.digits if c not in 'O0Il1o')
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def gen_username():
    while True:
        name = 'haydovchi' + ''.join(secrets.choice(string.digits) for _ in range(5))
        if not User.objects.filter(username=name).exists():
            return name


def get_driver(tg_id):
    return Driver.objects.select_related('user').filter(telegram_id=tg_id).first()


def parse_int(text, maximum):
    digits = re.sub(r'[\s,._]', '', text or '')
    if digits.isdigit():
        value = int(digits)
        if 0 < value <= maximum:
            return value
    return None


def menu_kb():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_TAKSI, BTN_BENZIN)
    kb.row(BTN_GAZ, BTN_MOY)
    kb.row(BTN_WASH, BTN_REPAIR)
    kb.row(BTN_FOOD, BTN_PARKING)
    kb.row(BTN_TOLL, BTN_PARTS)
    kb.row(BTN_START, BTN_FINISH)
    kb.row(BTN_TODAY, BTN_HISTORY)
    kb.row(BTN_REMIND, BTN_SERVICE)
    kb.row(BTN_CARS, BTN_PASS)
    return kb


def send_credentials(chat_id, username, password, title):
    bot.send_message(
        chat_id,
        f"{title}\n\n"
        f"👤 Username: <code>{username}</code>\n"
        f"🔑 Parol: <code>{password}</code>\n\n"
        f"🌐 Sayt: {settings.SITE_URL}\n\n"
        "Shu ma'lumotlar bilan saytga kirasiz (ustiga bossangiz nusxalanadi).",
        parse_mode='HTML',
        reply_markup=menu_kb(),
    )


def download_photo(m):
    info = bot.get_file(m.photo[-1].file_id)
    return bot.download_file(info.file_path)


def photo_file(data, prefix, driver):
    return ContentFile(data, name=f'{prefix}_{driver.id}_{int(time())}.jpg')


def interrupted(m):
    """Foydalanuvchi kutilayotgan javob o'rniga boshqa narsa bosgan bo'lsa True qaytaradi."""
    text = m.text or ''
    if text == '/cancel':
        bot.send_message(m.chat.id, 'Bekor qilindi.', reply_markup=menu_kb())
        return True
    if text.startswith('/start'):
        on_start(m)
        return True
    if text in MENU:
        route(m)
        return True
    return False


# ---------------------------------------------------------------- ro'yxatdan o'tish
@bot.message_handler(commands=['start'])
@safe
def on_start(m):
    driver = get_driver(m.from_user.id)
    if driver:
        car = driver.active_car
        bot.send_message(
            m.chat.id,
            f'Qaytganingiz bilan! 👋\nUsername: {driver.user.username}\n'
            + (f'🚘 Faol mashina: {car.name}\n' if car else '')
            + '\nPastdagi tugmalardan foydalaning.\n\n' + EXAMPLE,
            reply_markup=menu_kb(),
        )
        if not car:
            start_car_add(m.chat.id, first=True)
        return

    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row(BTN_REGISTER)
    bot.send_message(
        m.chat.id,
        "Salom! 👋 HaydovchiHisob botiga xush kelibsiz.\n\n"
        "Kunlik daromad, xarajat va mashina probegini shu yerda yozib borasiz.\n\n"
        "Boshlash uchun «Ro'yxatdan o'tish» tugmasini bosing.",
        reply_markup=kb,
    )


@bot.message_handler(func=lambda m: m.text == BTN_REGISTER)
@safe
def on_register(m):
    if get_driver(m.from_user.id):
        bot.send_message(m.chat.id, "Siz allaqachon ro'yxatdan o'tgansiz.", reply_markup=menu_kb())
        return

    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    kb.add(types.KeyboardButton(BTN_CONTACT, request_contact=True))
    bot.send_message(m.chat.id, 'Raqamingizni tasdiqlash uchun pastdagi tugmani bosing 👇', reply_markup=kb)


@bot.message_handler(content_types=['contact'])
@safe
def on_contact(m):
    contact = m.contact

    # Boshqa odamning raqamini yuborib bo'lmaydi: faqat o'zining kontakti qabul qilinadi
    if contact.user_id != m.from_user.id:
        bot.send_message(m.chat.id, "❌ Faqat o'zingizning raqamingizni yuboring (pastdagi tugma orqali).")
        return

    if get_driver(m.from_user.id):
        bot.send_message(m.chat.id, "Siz allaqachon ro'yxatdan o'tgansiz.", reply_markup=menu_kb())
        return

    phone = contact.phone_number if contact.phone_number.startswith('+') else '+' + contact.phone_number
    if Driver.objects.filter(phone=phone).exists():
        bot.send_message(m.chat.id, "Bu raqam boshqa Telegram akkauntga ulangan.")
        return

    password = gen_password()
    with transaction.atomic():
        user = User.objects.create_user(username=gen_username(), password=password)
        Driver.objects.create(user=user, telegram_id=m.from_user.id, phone=phone)

    send_credentials(m.chat.id, user.username, password, "✅ Raqamingiz tasdiqlandi. Akkauntingiz tayyor!")
    start_car_add(m.chat.id, first=True)


# ---------------------------------------------------------------- menyu tugmalari
def route(m):
    driver = get_driver(m.from_user.id)
    if not driver:
        bot.send_message(m.chat.id, "Avval ro'yxatdan o'ting: /start")
        return

    text = m.text
    if text in RECORD_BUTTONS:
        ask_amount(m, RECORD_BUTTONS[text])
    elif text == BTN_START:
        trip_start(m, driver)
    elif text == BTN_FINISH:
        trip_finish(m, driver)
    elif text == BTN_TODAY:
        send_today(m.chat.id, driver)
    elif text == BTN_HISTORY:
        send_history(m.chat.id, driver)
    elif text == BTN_CARS:
        send_cars(m.chat.id, driver)
    elif text == BTN_REMIND:
        send_reminders(m.chat.id, driver)
    elif text == BTN_SERVICE:
        ask_service_category(m.chat.id, driver)
    elif text == BTN_PASS:
        password = gen_password()
        driver.user.set_password(password)
        driver.user.save()
        Token.objects.filter(user=driver.user).delete()  # saytdagi eski kirishlar yopiladi
        send_credentials(m.chat.id, driver.user.username, password, '🔑 Yangi parol tayyor:')


@bot.message_handler(commands=['cancel'])
@safe
def on_cancel(m):
    bot.clear_step_handler_by_chat_id(m.chat.id)
    bot.send_message(m.chat.id, 'Bekor qilindi.', reply_markup=menu_kb())


@bot.message_handler(func=lambda m: m.text in MENU)
@safe
def on_menu(m):
    route(m)


def send_today(chat_id, driver):
    car = driver.active_car
    s = services.day_summary(driver, car)
    bot.send_message(
        chat_id,
        "📊 Bugungi hisob" + (f" — {car.name}" if car else '') + "\n\n"
        f"⬆️ Daromad: {fmt(s['income'])} so'm\n"
        f"⬇️ Xarajat: {fmt(s['expense'])} so'm\n"
        f"💰 Sof foyda: {money(s['profit'])} so'm\n"
        f"🚗 Yurilgan: {fmt(s['km'])} km",
        reply_markup=menu_kb(),
    )


def send_history(chat_id, driver):
    car = driver.active_car
    if not car:
        bot.send_message(chat_id, "Avval mashina qo'shing: «🚘 Mashinalarim»", reply_markup=menu_kb())
        return
    items = services.car_history(driver, car)[:15]
    lines = [f'📜 {car.name} tarixi (oxirgi {len(items)} ta)\n']
    for it in items:
        when = timezone.localtime(it['at']).strftime('%d.%m %H:%M')
        o = it['obj']
        if it['type'] == 'record':
            sign = '+' if o.type == 'taksi' else '−'
            lines.append(f"{when} · {ICONS[o.type]} {LABELS[o.type]} {sign}{fmt(o.amount)}")
        else:
            lines.append(f"{when} · 📍 {o.get_kind_display()}: {fmt(o.km)} km")
    if not items:
        lines.append('Hali hech narsa yozilmagan.')
    bot.send_message(chat_id, '\n'.join(lines), reply_markup=menu_kb())


# ---------------------------------------------------------------- daromad / xarajat
def apply_record(chat_id, driver, kind, amount, car=None):
    """Yozuvni saqlaydi va sof foydani ko'rsatadi. Matn, ovoz va tugma uchun bir xil."""
    rec = services.add_record(driver, kind, amount, car=car)
    target = rec.car
    s = services.day_summary(driver, target)
    sign = '+' if kind == 'taksi' else '−'
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton('↩️ Xato — bekor qilish', callback_data=f'undo:{rec.id}'))
    bot.send_message(
        chat_id,
        f"✅ Yozildi{' — ' + target.name if target else ''}\n"
        f"{ICONS[kind]} {LABELS[kind]} {sign}{fmt(amount)} so'm\n\n"
        f"💰 Bugungi sof foyda: {money(s['profit'])} so'm",
        reply_markup=kb,
    )
    return rec


def ask_amount(m, kind):
    msg = bot.send_message(
        m.chat.id,
        f"{LABELS[kind]}: summani yozing (so'm).\nMasalan: 50000\n\nBekor qilish: /cancel",
    )
    bot.register_next_step_handler(msg, got_amount, kind)


@safe
def got_amount(m, kind):
    if interrupted(m):
        return
    amount = parse_int(m.text, services.MAX_AMOUNT)
    if not amount:
        # "20 ming" kabi yozsa ham tushunamiz
        amount = nlp.extract_amount(m.text or '')
    if not amount:
        msg = bot.send_message(m.chat.id, 'Faqat raqam yozing, masalan: 50000\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_amount, kind)
        return

    driver = get_driver(m.from_user.id)
    apply_record(m.chat.id, driver, kind, amount)


def handle_free_text(chat_id, driver, text):
    """Matn yoki ovozdan tushunilgan bot buyruqlarini bajaradi. Tushunmasa False qaytaradi."""
    normalized = nlp.normalize(text)

    # Harakatlar turini ovozli/tekstli xabar bilan ham bajarish
    if any(k in normalized for k in ('bugungi hisob', 'bugungi hisobot', 'bugungi natija')):
        send_today(chat_id, driver)
        return True
    if 'tarix' in normalized:
        send_history(chat_id, driver)
        return True
    if any(k in normalized for k in ('mashinalarim', 'mashinalar royxati', 'mashina royxati')):
        send_cars(chat_id, driver)
        return True
    if any(k in normalized for k in ('yangi parol', 'parolni yangila', 'parolni almashtir')):
        password = gen_password()
        driver.user.set_password(password)
        driver.user.save()
        Token.objects.filter(user=driver.user).delete()
        send_credentials(chat_id, driver.user.username, password, '🔑 Yangi parol tayyor:')
        return True
    if any(k in normalized for k in ('yolni boshlash', 'yolga chiqish', 'yolga chiqamiz', 'safarga chiqish')):
        voice_message = SimpleNamespace(chat=SimpleNamespace(id=chat_id), text=text)
        trip_start(voice_message, driver)
        return True
    if any(k in normalized for k in ('yolni tugatish', 'yol tugadi', 'safardan qaytdim')):
        voice_message = SimpleNamespace(chat=SimpleNamespace(id=chat_id), text=text)
        trip_finish(voice_message, driver)
        return True
    if any(k in normalized for k in ('mashina qoshish', 'yangi mashina', 'mashina kiritish')):
        start_car_add(chat_id)
        return True

    # Ovozli buyruq bilan mashinani faollashtirish
    if any(k in normalized for k in ('o\'tish', 'otish', 'faol mashina', 'tanla')):
        names = list(driver.cars.values_list('name', flat=True))
        car_name = nlp.detect_car(text, names)
        car = driver.cars.filter(name=car_name).first() if car_name else None
        if car:
            services.switch_car(driver, car)
            s = services.day_summary(driver, car)
            bot.send_message(
                chat_id,
                f"✅ Faol mashina: {car.name} ({fmt(car.current_km)} km)\n"
                f"💰 Bugungi sof foyda: {money(s['profit'])} so'm\n\n"
                "Endi yozuvlar shu mashinaga ketadi.",
                reply_markup=menu_kb(),
            )
            return True

    # Eslatmalar: «moy almashtirdim 200000 km», «osago 15.03.2027»
    if try_service_text(chat_id, driver, normalized, text):
        return True
    if try_document_text(chat_id, driver, normalized, text):
        return True

    names = list(driver.cars.values_list('name', flat=True))
    p = nlp.parse_command(text, names)
    car = driver.cars.filter(name=p.car).first() if p.car else None

    if p.kind and p.amount:
        apply_record(chat_id, driver, p.kind, p.amount, car=car)
        return True

    if p.amount:
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(*[
            types.InlineKeyboardButton(f'{ICONS[k]} {LABELS[k]}', callback_data=f'rk:{k}:{p.amount}:{car.id if car else 0}')
            for k in LABELS
        ])
        bot.send_message(chat_id, f"{fmt(p.amount)} so'm — bu nima?", reply_markup=kb)
        return True
    return False


# ---------------------------------------------------------------- ovozli xabar
@bot.message_handler(content_types=['voice', 'audio'])
@safe
def on_voice(m):
    driver = get_driver(m.from_user.id)
    if not driver:
        bot.send_message(m.chat.id, "Avval ro'yxatdan o'ting: /start")
        return
    if not stt.is_configured():
        bot.send_message(
            m.chat.id,
            "🎤 Ovozli xabar hozircha sozlanmagan (STT_API_KEY yo'q). Matn bilan yozing.\n\n" + EXAMPLE,
        )
        return

    media = m.voice or m.audio
    info = bot.get_file(media.file_id)
    audio = bot.download_file(info.file_path)

    bot.send_chat_action(m.chat.id, 'typing')
    try:
        text = stt.transcribe(audio, hint_words=list(driver.cars.values_list('name', flat=True)))
    except stt.STTError as e:
        bot.send_message(m.chat.id, f"🎤 {e}\nMatn bilan yozing yoki qayta ayting.")
        return

    bot.send_message(m.chat.id, f'🎤 Eshitdim: «{text}»')
    if not handle_free_text(m.chat.id, driver, text):
        bot.send_message(m.chat.id, "Tushunmadim 🤔 Summa va turini ayting.\n" + EXAMPLE)


# ---------------------------------------------------------------- mashinalar
def cars_markup(driver):
    kb = types.InlineKeyboardMarkup(row_width=1)
    for c in driver.cars.all():
        if not c.is_active:
            kb.add(types.InlineKeyboardButton(f"🔄 {c.name} ga o'tish", callback_data=f'car:{c.id}'))
    kb.add(types.InlineKeyboardButton("➕ Mashina qo'shish", callback_data='caradd'))
    return kb


def send_cars(chat_id, driver):
    cars = list(driver.cars.all())
    if not cars:
        start_car_add(chat_id, first=True)
        return
    lines = ['🚘 Mashinalarim\n']
    for c in cars:
        st = services.car_stats(c)
        lines.append(
            f"{'✅' if c.is_active else '▫️'} {c.name} — {fmt(c.current_km)} km\n"
            f"      jami sof foyda: {money(st['profit'])} so'm"
        )
    lines.append("\nYozuvlar ✅ belgili mashinaga ketadi.")
    bot.send_message(chat_id, '\n'.join(lines), reply_markup=cars_markup(driver))


def start_car_add(chat_id, first=False):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton('Cobalt', callback_data='carname:Cobalt'),
        types.InlineKeyboardButton('Malibu', callback_data='carname:Malibu'),
        types.InlineKeyboardButton('Nexia', callback_data='carname:Nexia'),
        types.InlineKeyboardButton('Spark', callback_data='carname:Spark'),
    )
    head = "🚘 Birinchi mashinangizni qo'shamiz." if first else "🚘 Yangi mashina qo'shamiz."
    bot.send_message(
        chat_id,
        f"{head}\n\nMashina nomini tanlang yoki yozing (masalan: Gentra).\nBekor qilish: /cancel",
        reply_markup=kb,
    )
    bot.register_next_step_handler_by_chat_id(chat_id, got_car_name)


@safe
def got_car_name(m):
    if interrupted(m):
        return
    name = ' '.join((m.text or '').split())
    if not name or len(name) > 40:
        bot.send_message(m.chat.id, 'Mashina nomini matn bilan yozing (masalan: Cobalt).\nBekor qilish: /cancel')
        bot.register_next_step_handler_by_chat_id(m.chat.id, got_car_name)
        return
    ask_car_photo(m.chat.id, name)


def ask_car_photo(chat_id, name):
    msg = bot.send_message(
        chat_id,
        f"🚘 {name}\n\nHozirgi probeg (spidometr) rasmini yuboring 📷\n\nBekor qilish: /cancel",
    )
    bot.register_next_step_handler(msg, got_car_photo, name)


@safe
def got_car_photo(m, name):
    if interrupted(m):
        return
    if not m.photo:
        msg = bot.send_message(m.chat.id, 'Iltimos, spidometr rasmini yuboring 📷 (matn emas).\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_car_photo, name)
        return
    data = download_photo(m)
    msg = bot.send_message(m.chat.id, "Mashina yilini yozing. Masalan: 2020")
    bot.register_next_step_handler(msg, got_car_year, name, data)


@safe
def got_car_year(m, name, photo):
    if interrupted(m):
        return
    year = parse_int(m.text, datetime.now().year + 1)
    if not year or year < 1900:
        msg = bot.send_message(m.chat.id, 'Mashina yilini to\'g\'ri yozing, masalan: 2020\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_car_year, name, photo)
        return

    msg = bot.send_message(m.chat.id, "Endi spidometr ko'rsatkichini (km) yozing.\nMasalan: 125400")
    bot.register_next_step_handler(msg, got_car_km, name, photo, year)


@safe
def got_car_km(m, name, photo, year=None):
    if interrupted(m):
        return
    km = parse_int(m.text, services.MAX_KM)
    if not km:
        msg = bot.send_message(m.chat.id, 'Faqat raqam yozing, masalan: 125400\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_car_km, name, photo, year)
        return

    driver = get_driver(m.from_user.id)
    had_cars = driver.cars.exists()
    try:
        car = services.add_car(driver, name, km, photo_file(photo, 'car', driver), year=year)
    except services.ServiceError as e:
        bot.send_message(m.chat.id, f'⚠️ {e}', reply_markup=menu_kb())
        return

    text = f"✅ {car.name} qo'shildi.\n📅 Yili: {car.year or '-'}\n📍 Probeg {fmt(km)} km tarixga yozildi."
    if not had_cars:
        bot.send_message(m.chat.id, text + f"\n\n{car.name} faol mashina. Endi yozuvlar shu mashinaga ketadi.\n\n" + EXAMPLE, reply_markup=menu_kb())
        return

    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton(f"✅ Ha, {car.name} ga o'tish", callback_data=f'car:{car.id}'),
        types.InlineKeyboardButton('Yo‘q', callback_data='noop'),
    )
    bot.send_message(m.chat.id, text + '\n\nShu mashinaga o‘tamizmi?', reply_markup=kb)


# ---------------------------------------------------------------- inline tugmalar
@bot.callback_query_handler(func=lambda c: True)
@safe
def on_callback(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    driver = get_driver(call.from_user.id)
    if not driver:
        bot.send_message(chat_id, "Avval ro'yxatdan o'ting: /start")
        return

    data = call.data or ''
    if data == 'noop':
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)

    elif data.startswith('undo:'):
        ok = services.delete_record(driver, int(data.split(':')[1]))
        bot.edit_message_text(
            '↩️ Bekor qilindi, yozuv o‘chirildi.' if ok else 'Bu yozuv allaqachon o‘chirilgan.',
            chat_id,
            call.message.message_id,
        )

    elif data.startswith('car:'):
        car = services.find_car(driver, int(data.split(':')[1]))
        services.switch_car(driver, car)
        s = services.day_summary(driver, car)
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
        bot.send_message(
            chat_id,
            f"✅ Faol mashina: {car.name} ({fmt(car.current_km)} km)\n"
            f"💰 Bugungi sof foyda: {money(s['profit'])} so'm\n\n"
            "Endi yozuvlar shu mashinaga ketadi.",
            reply_markup=menu_kb(),
        )

    elif data == 'caradd':
        start_car_add(chat_id)

    elif data.startswith('carname:'):
        bot.clear_step_handler_by_chat_id(chat_id)
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
        ask_car_photo(chat_id, data.split(':', 1)[1])

    elif data.startswith('rk:'):
        _, kind, amount, car_id = data.split(':')
        car = driver.cars.filter(pk=int(car_id)).first() if int(car_id) else None
        bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
        apply_record(chat_id, driver, kind, int(amount), car=car)

    elif data.startswith(('svc:', 'doc:')):
        handle_reminder_callback(call, driver, data)


# ---------------------------------------------------------------- yo'lni boshlash
def need_car(chat_id, driver):
    if driver.active_car:
        return False
    bot.send_message(chat_id, "Avval mashina qo'shing — probeg mashinaga yoziladi.")
    start_car_add(chat_id, first=not driver.cars.exists())
    return True


def trip_start(m, driver):
    if need_car(m.chat.id, driver):
        return
    if driver.trips.filter(end_km__isnull=True).exists():
        bot.send_message(
            m.chat.id,
            "⚠️ Sizda tugallanmagan yo'l bor. Avval «🏁 Yo'lni tugatish» tugmasini bosing.",
        )
        return
    msg = bot.send_message(
        m.chat.id,
        f"🚗 {driver.active_car.name}: yo'lga chiqishdan oldin spidometr rasmini yuboring 📷\n\nBekor qilish: /cancel",
    )
    bot.register_next_step_handler(msg, got_start_photo)


@safe
def got_start_photo(m):
    if interrupted(m):
        return
    if not m.photo:
        msg = bot.send_message(m.chat.id, 'Iltimos, spidometr rasmini yuboring 📷 (matn emas).\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_start_photo)
        return
    data = download_photo(m)
    msg = bot.send_message(m.chat.id, "Endi spidometr ko'rsatkichini (km) yozing.\nMasalan: 125400")
    bot.register_next_step_handler(msg, got_start_km, data)


@safe
def got_start_km(m, photo):
    if interrupted(m):
        return
    km = parse_int(m.text, services.MAX_KM)
    if not km:
        msg = bot.send_message(m.chat.id, 'Faqat raqam yozing, masalan: 125400\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_start_km, photo)
        return

    driver = get_driver(m.from_user.id)
    services.start_trip(driver, km, photo_file(photo, 'start', driver))
    bot.send_message(
        m.chat.id,
        f"✅ Yo'l boshlandi! Boshlang'ich: {fmt(km)} km\n\n"
        "Yo'l tugagach «🏁 Yo'lni tugatish» tugmasini bosing. Yo'lingiz bexatar bo'lsin 🛣",
        reply_markup=menu_kb(),
    )


# ---------------------------------------------------------------- yo'lni tugatish
def trip_finish(m, driver):
    if not driver.trips.filter(end_km__isnull=True).exists():
        bot.send_message(m.chat.id, "Faol yo'l yo'q. Avval «🚗 Yo'lni boshlash» tugmasini bosing.")
        return
    msg = bot.send_message(
        m.chat.id,
        "🏁 Yo'l tugadi. Spidometrning hozirgi rasmini yuboring 📷\n\nBekor qilish: /cancel",
    )
    bot.register_next_step_handler(msg, got_end_photo)


@safe
def got_end_photo(m):
    if interrupted(m):
        return
    if not m.photo:
        msg = bot.send_message(m.chat.id, 'Iltimos, spidometr rasmini yuboring 📷 (matn emas).\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_end_photo)
        return
    data = download_photo(m)
    msg = bot.send_message(m.chat.id, "Endi yakuniy ko'rsatkichni (km) yozing.\nMasalan: 125460")
    bot.register_next_step_handler(msg, got_end_km, data)


@safe
def got_end_km(m, photo):
    if interrupted(m):
        return
    driver = get_driver(m.from_user.id)
    trip = driver.trips.filter(end_km__isnull=True).first()
    if not trip:
        bot.send_message(m.chat.id, "Faol yo'l topilmadi.", reply_markup=menu_kb())
        return

    km = parse_int(m.text, services.MAX_KM)
    if not km or km < trip.start_km:
        msg = bot.send_message(
            m.chat.id,
            f"Raqam {fmt(trip.start_km)} km dan kam bo'lmasligi kerak. Qayta yozing.\nBekor qilish: /cancel",
        )
        bot.register_next_step_handler(msg, got_end_km, photo)
        return

    services.finish_trip(driver, trip, km, photo_file(photo, 'end', driver))
    bot.send_message(
        m.chat.id,
        f"✅ Yo'l yozildi!\n\n🚗 Bosib o'tilgan: {fmt(trip.distance)} km\n"
        f"({fmt(trip.start_km)} → {fmt(trip.end_km)})",
        reply_markup=menu_kb(),
    )


# ---------------------------------------------------------------- eslatmalar
SERVICE_VERBS = ('almashtir', 'alishtir', 'yangilad', 'yangilat', 'ozgartir')
DOC_WORDS = {
    'osago': ('osago', 'sugurta', 'strahovka'),
    'inspection': ('texnik korik', 'tehosmotr', 'korik'),
    'license': ('guvohnoma', 'prava'),
    'taxi_permit': ('litsenziya', 'ruxsatnoma'),
    'tinting': ('tonirovka',),
}
STATUS_MARK = {'overdue': '🔴', 'soon': '🟡', 'ok': '🟢'}
DIGEST_HOUR = 20  # kunlik eslatma shu soatdan keyin yuboriladi (Toshkent vaqti)


def fmt_date(d):
    return d.strftime('%d.%m.%Y')


def left_text(value, unit):
    if value <= 0:
        return f"{fmt(abs(value))} {unit} o'tib ketdi"
    return f'{fmt(value)} {unit} qoldi'


def part_line(p):
    bits = []
    if p['km_left'] is not None:
        bits.append(left_text(p['km_left'], 'km'))
    if p['days_left'] is not None:
        bits.append(left_text(p['days_left'], 'kun'))
    return f"{STATUS_MARK.get(p['status'], '▫️')} {p['name']}: " + ', '.join(bits)


def doc_line(d):
    days = d['days_left']
    if days < 0:
        when = f'{fmt(-days)} kun oldin tugagan'
    elif days == 0:
        when = 'bugun tugaydi'
    else:
        when = f"{fmt(days)} kun qoldi ({fmt_date(d['expires_on'])})"
    return f"{STATUS_MARK[d['status']]} {d['title']}: {when}"


def parse_date(text):
    mt = re.search(r'(\d{1,2})[./\-](\d{1,2})[./\-](\d{4})', text or '')
    if not mt:
        return None
    try:
        return date(int(mt.group(3)), int(mt.group(2)), int(mt.group(1)))
    except ValueError:
        return None


def parse_km(text):
    """Matndan probegni topadi ("200 000 km", "125400"). "120 ming" kabi narxlarni o'tkazib yuboradi."""
    t = (text or '').lower()
    for mt in re.finditer(r'(\d{1,3}(?:[ .,]\d{3})+|\d{4,7})(?!\d)', t):
        tail = t[mt.end():mt.end() + 12].strip()
        if tail.startswith(('ming', 'som', "so'm", 'mln', 'million')):
            continue
        value = int(re.sub(r'\D', '', mt.group(1)))
        if 1000 <= value <= services.MAX_KM:
            return value
    return None


def find_part_by_text(normalized):
    pairs = []
    for part in ServicePart.objects.filter(is_active=True):
        for kw in part.keywords.split(','):
            kw = kw.strip()
            if kw:
                pairs.append((kw, part))
    pairs.sort(key=lambda x: len(x[0]), reverse=True)  # uzunrog'i oldin: "moy filtri" > "moy"
    text = ' '.join(normalized.split())
    for kw, part in pairs:
        if re.search(r'(?<!\w)' + re.escape(kw), text):  # so'z boshidan ("shina" "mashina" ga tushmaydi)
            return part
    return None


def reminders_text(ov):
    car = ov['car']
    head = '🔔 Eslatmalar' + (f" — {car['name']} ({fmt(car['current_km'])} km)" if car else '')
    parts = [p for p in ov['parts'] if p['status'] in ('overdue', 'soon', 'ok')]
    lines = [head, '']
    if not car:
        lines += ["Mashina qo'shilmagan: qismlar eslatmasi ishlamaydi.", '']
    elif parts:
        lines.append('Qismlar:')
        lines += [part_line(p) for p in parts[:12]]
        if len(parts) > 12:
            lines.append(f'... va yana {len(parts) - 12} ta')
        lines.append('')
    else:
        lines += ["Qismlar: hali belgilanmagan. «🛠 Almashtirdim» orqali oxirgi almashtirilganlarini yozing.", '']
    if ov['documents']:
        lines.append('Hujjatlar:')
        lines += [doc_line(d) for d in ov['documents']]
    else:
        lines.append("Hujjatlar: hali qo'shilmagan (OSAGO, texnik ko'rik, guvohnoma).")
    return '\n'.join(lines)


def reminders_kb(ov):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton('🛠 Almashtirdim', callback_data='svc:menu'),
        types.InlineKeyboardButton("➕ Hujjat", callback_data='doc:add'),
    )
    for d in ov['documents']:
        kb.add(types.InlineKeyboardButton(f"🗑 {d['title']}", callback_data=f"doc:del:{d['id']}"))
    return kb


def send_reminders(chat_id, driver):
    ov = services.reminders_overview(driver, driver.active_car)
    bot.send_message(chat_id, reminders_text(ov), reply_markup=reminders_kb(ov))


@bot.message_handler(commands=['eslatma'])
@safe
def on_remind_cmd(m):
    driver = get_driver(m.from_user.id)
    if not driver:
        bot.send_message(m.chat.id, "Avval ro'yxatdan o'ting: /start")
        return
    send_reminders(m.chat.id, driver)


@bot.message_handler(commands=['eslatma_on', 'eslatma_off'])
@safe
def on_remind_toggle(m):
    driver = get_driver(m.from_user.id)
    if not driver:
        bot.send_message(m.chat.id, "Avval ro'yxatdan o'ting: /start")
        return
    driver.reminders_enabled = (m.text or '').startswith('/eslatma_on')
    driver.save(update_fields=['reminders_enabled'])
    bot.send_message(
        m.chat.id,
        f"Kunlik eslatma yoqildi (har kuni soat {DIGEST_HOUR}:00 dan keyin)."
        if driver.reminders_enabled else "Kunlik eslatma o'chirildi. Yoqish: /eslatma_on",
        reply_markup=menu_kb(),
    )


# ---- qism almashtirildi
def service_category_kb():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(*[types.InlineKeyboardButton(label, callback_data=f'svc:c:{key}') for key, label in ServicePart.CATEGORIES])
    return kb


def ask_service_category(chat_id, driver):
    if need_car(chat_id, driver):
        return
    bot.send_message(chat_id, "🛠 Nimani almashtirdingiz? Bo'limni tanlang:", reply_markup=service_category_kb())


def send_service_done(chat_id, car, part, log_obj):
    st = services.part_status(car, part, log_obj)
    lines = [f'✅ {part.name} belgilandi', f'📍 {fmt(log_obj.km)} km, {fmt_date(log_obj.date)}']
    nxt = []
    if st['next_km'] is not None:
        nxt.append(f"{fmt(st['next_km'])} km da ({fmt(max(st['km_left'], 0))} km qoldi)")
    if st['next_date'] is not None:
        nxt.append(f"{fmt_date(st['next_date'])} gacha")
    if nxt:
        lines.append('Keyingisi: ' + ' yoki '.join(nxt) + ' (qaysi biri oldin kelsa)')
    else:
        lines.append("Bu qism uchun muddat belgilanmagan, faqat tarixga yozildi.")
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton('↩️ Xato — bekor qilish', callback_data=f'svc:undo:{log_obj.id}'))
    bot.send_message(chat_id, '\n'.join(lines), reply_markup=kb)


def finish_service(chat_id, driver, part_id, km):
    car = driver.active_car
    part = services.find_part(part_id)
    log_obj = services.mark_service(driver, car, part, km=km)
    send_service_done(chat_id, car, part, log_obj)


@safe
def got_service_km(m, part_id):
    if interrupted(m):
        return
    km = parse_int(m.text, services.MAX_KM)
    if not km:
        msg = bot.send_message(m.chat.id, 'Faqat raqam yozing, masalan: 125400\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_service_km, part_id)
        return
    finish_service(m.chat.id, get_driver(m.from_user.id), part_id, km)


def try_service_text(chat_id, driver, normalized, text):
    """«moy almashtirdim 200000 km» kabi matn/ovozni tushunadi."""
    if not any(v in normalized for v in SERVICE_VERBS):
        return False
    part = find_part_by_text(normalized)
    if not part:
        return False
    if need_car(chat_id, driver):
        return True
    finish_service(chat_id, driver, part.id, parse_km(text))
    return True


# ---- hujjatlar
def ask_doc_date(chat_id, kind, title=''):
    label = title or dict(DocumentReminder.KINDS)[kind]
    msg = bot.send_message(
        chat_id,
        f"{label}: amal qilish muddati tugaydigan sanani yozing (kun.oy.yil).\nMasalan: 15.03.2027\nBekor qilish: /cancel",
    )
    bot.register_next_step_handler(msg, got_doc_date, kind, title)


@safe
def got_doc_title(m, kind):
    if interrupted(m):
        return
    title = ' '.join((m.text or '').split())
    if not title or len(title) > 80:
        msg = bot.send_message(m.chat.id, 'Hujjat nomini qisqa yozing (masalan: Haydovchi tibbiy ko\'rigi).\nBekor qilish: /cancel')
        bot.register_next_step_handler(msg, got_doc_title, kind)
        return
    ask_doc_date(m.chat.id, kind, title)


@safe
def got_doc_date(m, kind, title):
    if interrupted(m):
        return
    day = parse_date(m.text)
    if not day:
        msg = bot.send_message(m.chat.id, "Sanani kun.oy.yil ko'rinishida yozing, masalan: 15.03.2027\nBekor qilish: /cancel")
        bot.register_next_step_handler(msg, got_doc_date, kind, title)
        return
    doc = services.add_document(get_driver(m.from_user.id), kind, day, title)
    bot.send_message(
        m.chat.id,
        f"✅ Saqlandi: {doc_line(services.document_status(doc))}\n\n"
        f"Muddatiga {services.SOON_DAYS} kun qolganda kunlik eslatmada ko'rsataman.",
        reply_markup=menu_kb(),
    )


def try_document_text(chat_id, driver, normalized, text):
    """«osago 15.03.2027» kabi matnni tushunadi (sana bo'lishi shart)."""
    day = parse_date(text)
    if not day:
        return False
    kind = next((k for k, words in DOC_WORDS.items() if any(w in normalized for w in words)), None)
    if not kind:
        return False
    doc = services.add_document(driver, kind, day)
    bot.send_message(chat_id, f"✅ Saqlandi: {doc_line(services.document_status(doc))}", reply_markup=menu_kb())
    return True


# ---- inline tugmalar (svc:..., doc:...)
def handle_reminder_callback(call, driver, data):
    chat_id = call.message.chat.id
    mid = call.message.message_id
    p = data.split(':')

    if data == 'svc:menu':
        ask_service_category(chat_id, driver)

    elif data == 'svc:back':
        bot.edit_message_text("🛠 Nimani almashtirdingiz? Bo'limni tanlang:", chat_id, mid, reply_markup=service_category_kb())

    elif p[:2] == ['svc', 'c']:
        label = dict(ServicePart.CATEGORIES).get(p[2], 'Qismlar')
        items = ServicePart.objects.filter(is_active=True, category=p[2])
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(*[types.InlineKeyboardButton(x.name, callback_data=f'svc:p:{x.id}') for x in items])
        kb.add(types.InlineKeyboardButton('⬅️ Orqaga', callback_data='svc:back'))
        bot.edit_message_text(f'{label}: qaysi qism?', chat_id, mid, reply_markup=kb)

    elif p[:2] == ['svc', 'p']:
        if need_car(chat_id, driver):
            return
        car = driver.active_car
        part = services.find_part(int(p[2]))
        bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton(f'Hozirgi probegda ({fmt(car.current_km)} km)', callback_data=f'svc:now:{part.id}'))
        msg = bot.send_message(
            chat_id,
            f'🛠 {part.name}\n\nNecha km da almashtirdingiz? Raqamni yozing yoki pastdagi tugmani bosing.\nBekor qilish: /cancel',
            reply_markup=kb,
        )
        bot.register_next_step_handler(msg, got_service_km, part.id)

    elif p[:2] == ['svc', 'now']:
        bot.clear_step_handler_by_chat_id(chat_id)
        bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
        finish_service(chat_id, driver, int(p[2]), None)

    elif p[:2] == ['svc', 'undo']:
        ok = services.delete_service_log(driver, int(p[2]))
        bot.edit_message_text('↩️ Bekor qilindi.' if ok else 'Bu yozuv allaqachon o‘chirilgan.', chat_id, mid)

    elif data == 'doc:add':
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(*[types.InlineKeyboardButton(label, callback_data=f'doc:k:{key}') for key, label in DocumentReminder.KINDS])
        bot.send_message(chat_id, 'Qaysi hujjat?', reply_markup=kb)

    elif p[:2] == ['doc', 'k']:
        bot.edit_message_reply_markup(chat_id, mid, reply_markup=None)
        if p[2] == 'other':
            msg = bot.send_message(chat_id, 'Hujjat nomini yozing.\nBekor qilish: /cancel')
            bot.register_next_step_handler(msg, got_doc_title, 'other')
        else:
            ask_doc_date(chat_id, p[2])

    elif p[:2] == ['doc', 'del']:
        services.delete_document(driver, int(p[2]))
        send_reminders(chat_id, driver)


# ---- kunlik eslatma (har kuni DIGEST_HOUR dan keyin, kuniga bir marta)
def build_digest(driver):
    ov = services.reminders_overview(driver, driver.active_car)
    parts = [x for x in ov['parts'] if x['status'] in ('overdue', 'soon')]
    docs = [x for x in ov['documents'] if x['status'] in ('overdue', 'soon')]
    if not parts and not docs:
        return None
    car = ov['car']
    lines = ['🔔 Kunlik eslatma' + (f" — {car['name']}" if car else ''), '']
    lines += [part_line(x) for x in parts]
    lines += [doc_line(x) for x in docs]
    lines += ['', "Almashtirgan bo'lsangiz «🛠 Almashtirdim» tugmasini bosing. O'chirish: /eslatma_off"]
    return '\n'.join(lines)


def send_digests():
    today = timezone.localdate()
    drivers = Driver.objects.filter(reminders_enabled=True).exclude(last_digest_date=today)
    for driver in drivers.select_related('user'):
        try:
            text = build_digest(driver)
            if text:
                bot.send_message(driver.telegram_id, text)
        except Exception:
            log.exception('Kunlik eslatma yuborilmadi (driver=%s)', driver.id)
        driver.last_digest_date = today  # xato bo'lsa ham bugun qayta urinmaymiz
        driver.save(update_fields=['last_digest_date'])


def digest_loop():
    while True:
        try:
            close_old_connections()
            if timezone.localtime().hour >= DIGEST_HOUR:
                send_digests()
        except Exception:
            log.exception('Eslatma oqimida xato')
        sleep(600)


# ---------------------------------------------------------------- boshqa xabarlar
@bot.message_handler(func=lambda m: True, content_types=['text'])
@safe
def fallback(m):
    driver = get_driver(m.from_user.id)
    if not driver:
        bot.send_message(m.chat.id, "Boshlash uchun /start ni bosing.")
        return
    if handle_free_text(m.chat.id, driver, m.text or ''):
        return
    bot.send_message(m.chat.id, 'Tushunmadim 🤔 Pastdagi tugmalardan foydalaning yoki yozing:\n' + EXAMPLE, reply_markup=menu_kb())


class Command(BaseCommand):
    help = 'Telegram botni ishga tushiradi'

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO)
        telebot.logger.setLevel(logging.INFO)  # DEBUG loglar konsolni to'ldirmasin

        me = bot.get_me()
        self.stdout.write(self.style.SUCCESS(f"Bot ishga tushdi: @{me.username}. To'xtatish: Ctrl+C"))
        bot.remove_webhook()
        threading.Thread(target=digest_loop, daemon=True, name='digest').start()
        bot.infinity_polling(skip_pending=True, timeout=10, long_polling_timeout=5)