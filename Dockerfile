FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /repo

COPY requirements.txt requirements.lock requirements-verifier.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock \
    && pip install --no-cache-dir -r requirements-verifier.txt -c requirements.lock \
    && python -m playwright install --with-deps chromium

COPY . /repo
RUN cp -a /repo/starter /app

ENV DJANGO_SETTINGS_MODULE=mendpaw.settings
WORKDIR /app
EXPOSE 8000
