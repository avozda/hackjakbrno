# One image for both backend services; docker-compose.yml picks the app per service.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

COPY requirements-services.txt .
RUN pip install --no-cache-dir -r requirements-services.txt

COPY app/__init__.py app/config.py app/events.py app/
COPY app/api app/api
COPY app/inference app/inference

RUN useradd --create-home --uid 10001 svc
USER svc
