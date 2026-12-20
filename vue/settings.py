import os
from pathlib import Path

from django.urls import reverse_lazy
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# override=True: .env dagi qiymatlar PowerShell/Windowsdagi eski o'zgaruvchilardan ustun turadi
load_dotenv(BASE_DIR / '.env', override=True)


def env(name, default=''):
    """Muhit o'zgaruvchisini oladi va tirnoq/bo'shliqlardan tozalaydi."""
    return (os.environ.get(name) or default).strip().strip('"\'').strip()


# SECURITY WARNING: keep the secret key used in production secret!
# Railway Variables ga yozing: SECRET_KEY=...
SECRET_KEY = env('SECRET_KEY', 'django-insecure-faqat-lokal-sinov-uchun-almashtiring')

# Productionda False. Lokalda .env ga DEBUG=True yozing.
DEBUG = env('DEBUG', 'False').lower() in ('1', 'true', 'yes')

# Barcha Railway domenlariga ruxsat (domen yozilishidagi xatolardan saqlaydi)
ALLOWED_HOSTS = ['.up.railway.app', 'localhost', '127.0.0.1']
CSRF_TRUSTED_ORIGINS = [
    'https://*.up.railway.app',
    'http://localhost:5173',
]

# Railway ortidagi proxy HTTPS ni to'g'ri taniy olishi uchun
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')


# Application definition

INSTALLED_APPS = [
    'unfold',  # admin dizayni: django.contrib.admin dan OLDIN turishi shart
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest',
    'rest_framework',
    'rest_framework.authtoken',  # login tokeni uchun shart
    'corsheaders',  # Vue frontend uchun
    'core',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',  # statik fayllarni productionda berish
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'vue.urls'
CORS_ALLOW_ALL_ORIGINS = True

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],  # admin dashboard shabloni shu yerda
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'vue.wsgi.application'


# Database
# Railway'da Volume ulasangiz, SQLITE_PATH=/data/db.sqlite3 deb Variables ga yozing,
# shunda ma'lumotlar har deployda o'chib ketmaydi.

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': env('SQLITE_PATH') or (BASE_DIR / 'db.sqlite3'),
    }
}


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization

LANGUAGE_CODE = 'en-us'

# "Bugun" Toshkent vaqti bilan hisoblanadi (UTC bo'lsa tunda sana adashadi)
TIME_ZONE = 'Asia/Tashkent'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)

STATIC_URL = '/static/'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]
STATIC_ROOT = BASE_DIR / 'staticfiles'


TELEGRAM_BOT_TOKEN = env('TELEGRAM_BOT_TOKEN') or env('BOT_TOKEN')
# Frontendning haqiqiy manzili (Railway Variables da SITE_URL orqali o'zgartirish mumkin)
SITE_URL = env('SITE_URL', 'https://haydovchihisob.up.railway.app')

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework.authentication.TokenAuthentication'],
}

# ---- Ovozli xabarni matnga aylantirish (Telegram bot) ----
STT_PROVIDER = env('STT_PROVIDER', 'aisha')   # aisha | elevenlabs | openai
STT_API_KEY = env('STT_API_KEY') or env('VOICELAB_API_KEY')
STT_BASE_URL = env('STT_BASE_URL') or env('VOICELAB_BASE_URL')
STT_MODEL = env('STT_MODEL')
STT_LANGUAGE = env('STT_LANGUAGE', 'uz')


# ---- Admin panel dizayni (django-unfold) ----
UNFOLD = {
    "SITE_TITLE": "HaydovchiHisob",
    "SITE_HEADER": "HaydovchiHisob",
    "SITE_SUBHEADER": "Boshqaruv paneli",
    "SITE_SYMBOL": "local_taxi",
    "SITE_URL": "/",
    "THEME": "dark",
    "BORDER_RADIUS": "12px",
    "COLORS": {
        "primary": {
            "50": "255 251 235",
            "100": "254 243 199",
            "200": "253 230 138",
            "300": "252 211 77",
            "400": "251 191 36",
            "500": "245 158 11",
            "600": "217 119 6",
            "700": "180 83 9",
            "800": "146 64 14",
            "900": "120 53 15",
            "950": "69 26 3",
        },
    },
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Asosiy",
                "separator": False,
                "items": [
                    {"title": "Boshqaruv paneli", "icon": "dashboard", "link": reverse_lazy("admin:index")},
                    {"title": "Haydovchilar", "icon": "groups", "link": reverse_lazy("admin:core_driver_changelist")},
                    {"title": "Mashinalar", "icon": "directions_car", "link": reverse_lazy("admin:core_car_changelist")},
                ],
            },
            {
                "title": "Hisob-kitob",
                "separator": True,
                "items": [
                    {"title": "Yozuvlar", "icon": "receipt_long", "link": reverse_lazy("admin:core_record_changelist")},
                    {"title": "Yo'llar", "icon": "route", "link": reverse_lazy("admin:core_trip_changelist")},
                    {"title": "Probeg tarixi", "icon": "speed", "link": reverse_lazy("admin:core_odometerlog_changelist")},
                ],
            },
            {
                "title": "Texnik xizmat",
                "separator": True,
                "items": [
                    {"title": "Qismlar katalogi", "icon": "build", "link": reverse_lazy("admin:core_servicepart_changelist")},
                    {"title": "Xizmat tarixi", "icon": "history", "link": reverse_lazy("admin:core_servicelog_changelist")},
                    {"title": "Hujjatlar", "icon": "description", "link": reverse_lazy("admin:core_documentreminder_changelist")},
                ],
            },
            {
                "title": "Boshqa",
                "separator": True,
                "items": [
                    {"title": "Mashina bozori", "icon": "storefront", "link": reverse_lazy("admin:core_marketplacelisting_changelist")},
                    {"title": "Foydalanuvchilar", "icon": "manage_accounts", "link": reverse_lazy("admin:auth_user_changelist")},
                    {"title": "Guruhlar", "icon": "shield_person", "link": reverse_lazy("admin:auth_group_changelist")},
                ],
            },
        ],
    },
    "DASHBOARD_CALLBACK": "core.dashboard.dashboard_callback",
}


# Email

MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}