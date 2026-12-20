#!/bin/bash
(while true; do python3 manage.py runbot; sleep 5; done) &
exec gunicorn vue.wsgi:application --bind 0.0.0.0:$PORT