#!/bin/bash
python3 manage.py migrate --noinput
python3 manage.py collectstatic --noinput
# Admin yaratish: faqat ikkala o'zgaruvchi berilgan bo'lsa (mavjud bo'lsa o'tkazib yuboriladi)
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python3 manage.py createsuperuser --noinput --email "${DJANGO_SUPERUSER_EMAIL:-}" || true
fi
(while true; do python3 manage.py runbot; sleep 5; done) &
exec gunicorn vue.wsgi:application --bind 0.0.0.0:$PORT