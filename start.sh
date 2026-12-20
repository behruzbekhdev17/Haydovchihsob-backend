#!/bin/bash
python3 manage.py migrate --noinput
python3 manage.py collectstatic --noinput
(while true; do python3 manage.py runbot; sleep 5; done) &
exec gunicorn vue.wsgi:application --bind 0.0.0.0:$PORT