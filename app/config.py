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

# --- api service (app/api) ---
MAX_PHOTO_BYTES = int(os.getenv("MAX_PHOTO_BYTES", str(10 * 1024 * 1024)))

# --- Tray tag reader: any OpenAI-compatible vision endpoint ---
# Local dev: Ollama (http://localhost:11434/v1, qwen3-vl:2b-instruct).
# Deployed: vLLM on Modal (deploy/modal/tag_model.py, Qwen/Qwen3-VL-2B-Instruct).
TAG_MODEL_URL = os.getenv("TAG_MODEL_URL", "http://localhost:11434/v1")
TAG_MODEL = os.getenv("TAG_MODEL", "qwen3-vl:2b-instruct")
TAG_MODEL_API_KEY = os.getenv("TAG_MODEL_API_KEY", "")
# Long enough to cover a Modal cold start (vLLM loading the model).
TAG_MODEL_TIMEOUT = float(os.getenv("TAG_MODEL_TIMEOUT", "300"))
