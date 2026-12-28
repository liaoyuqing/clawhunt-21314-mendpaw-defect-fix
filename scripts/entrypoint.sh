#!/usr/bin/env bash
set -euo pipefail
cd /app
python manage.py migrate --noinput
python manage.py seed_demo
mkdir -p /tmp/mendpaw-static
python manage.py collectstatic --noinput >/dev/null
exec gunicorn mendpaw.wsgi:application --bind "${WEB_BIND:-:8000}" --workers "${WEB_WORKERS:-4}" --keep-alive 30 --backlog 2048 --timeout 120