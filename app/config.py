"""Shared connection settings for hackathon code. Reads the repo-root .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-4-hydrogen")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1536"))

IRIS_HOST = os.getenv("IRIS_HOST", "localhost")
IRIS_PORT = int(os.getenv("IRIS_PORT", "1972"))
IRIS_WEB_PORT = int(os.getenv("IRIS_WEB_PORT", "52773"))
IRIS_USERNAME = os.getenv("IRIS_USERNAME", "SuperUser")
IRIS_PASSWORD = os.getenv("IRIS_PASSWORD", "SYS")
IRIS_NAMESPACE = os.getenv("IRIS_NAMESPACE", "FHIRSERVER")
FHIR_NAMESPACE = os.getenv("FHIR_NAMESPACE", "FHIRSERVER")
FHIR_BASE_URL = os.getenv("FHIR_BASE_URL", f"http://{IRIS_HOST}:{IRIS_WEB_PORT}/fhir/r4/")


def iris_connection(namespace: str | None = None):
    """Open a DB-API connection to IRIS (intersystems-irispython)."""
    import iris

    return iris.connect(IRIS_HOST, IRIS_PORT, namespace or IRIS_NAMESPACE, IRIS_USERNAME, IRIS_PASSWORD)

# --- Backend services (app/api, app/inference) ---
# Docker Compose overrides these for the containers (kafka:9092, host.docker.internal for IRIS).
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9094")
PLATE_PHOTO_TOPIC = os.getenv("PLATE_PHOTO_TOPIC", "plate-photos")
INFERENCE_GROUP_ID = os.getenv("INFERENCE_GROUP_ID", "inference")
MAX_PHOTO_BYTES = int(os.getenv("MAX_PHOTO_BYTES", str(10 * 1024 * 1024)))
