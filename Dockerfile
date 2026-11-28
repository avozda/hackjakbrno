# api service (FastAPI). Railway builds this (railway.json); IRIS has its own image in deploy/iris.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
WORKDIR /srv

COPY requirements-services.txt .
RUN pip install --no-cache-dir -r requirements-services.txt

# Kitchen menu CSVs: loaded into IRIS by the pre-deploy bootstrap (app/scripts/bootstrap_iris.py)
COPY hack-jak-brno-kolik-toho-pacient-snedl/*.csv hack-jak-brno-kolik-toho-pacient-snedl/
# llm.py: leftover estimation (app/tray/leftovers.py) imports it lazily, so a missing copy only
# fails on the first after photo, not at startup.
COPY app/__init__.py app/config.py app/llm.py app/
COPY app/api app/api
COPY app/tray app/tray
# Meal context for the leftover prompt (app/tray/leftovers.py, LEFTOVER_PROMPT=v2): a csv lookup with
# no dependencies. The rest of app/vision (the local vision pipeline: torch, weights) is not in this image.
COPY app/vision/__init__.py app/vision/menu.py app/vision/kontext_jidel.csv app/vision/
COPY app/scripts/__init__.py app/scripts/bootstrap_iris.py app/scripts/load_kitchen.py app/scripts/setup_fhir_sql.py app/scripts/setup_iris_interop.py app/scripts/
COPY app/scripts/iris_src/Stoptusin app/scripts/iris_src/Stoptusin

RUN useradd --create-home --uid 10001 svc
USER svc

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.api.main:app --host 0.0.0.0 --port ${PORT}"]
