"""Shared connection settings for hackathon code. Reads the repo-root .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gemini-4-hydrogen")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001")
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
