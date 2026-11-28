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
# Uploads with the header X-Fake-AI: 1 skip the vision model (app/tray/fake_ai.py; the app's debug
# menu sends it for end-to-end tests). ALLOW_FAKE_AI=0 makes the api ignore the header.
ALLOW_FAKE_AI = os.getenv("ALLOW_FAKE_AI", "1").strip() != "0"
# Optional shared secret: when set, X-Fake-AI is honoured only with a matching X-Fake-AI-Key (the
# development app sends it from mobile/.env.local), so a production app or a stranger can't fake
# meals. Unset: as before (ALLOW_FAKE_AI alone decides).
FAKE_AI_KEY = os.getenv("FAKE_AI_KEY", "").strip()

# --- Leftover estimation (before/after tray photos -> fraction left per menu item) ---
# Hosted vision LLM. A bare name is a Gemini model; "openai:<model>" / "anthropic:<model>" pick
# another LangChain provider (its package and API key must be installed / set).
LEFTOVER_MODEL = os.getenv("LEFTOVER_MODEL") or CHAT_MODEL
# Sampling temperature for leftover estimation (0.0 = deterministic on single-sample runs).
LEFTOVER_TEMPERATURE = float(os.getenv("LEFTOVER_TEMPERATURE", "0.0"))
# Calls per tray; >1 takes the per-item median (steadier, N times the cost).
LEFTOVER_SAMPLES = int(os.getenv("LEFTOVER_SAMPLES", "1"))
# With samples > 1: answer once this many calls are back (default: a majority, 2 of 3) plus up to
# LEFTOVER_GRACE seconds for the rest, so the slowest call does not set the latency. = samples waits for all.
LEFTOVER_QUORUM = int(os.getenv("LEFTOVER_QUORUM", "0")) or None
LEFTOVER_GRACE = float(os.getenv("LEFTOVER_GRACE", "2"))
# Long edge of the images sent to the model.
LEFTOVER_MAX_EDGE = int(os.getenv("LEFTOVER_MAX_EDGE", "1280"))
LEFTOVER_TIMEOUT = float(os.getenv("LEFTOVER_TIMEOUT", "120"))  # seconds per model call
# Gemini 3+ thinking level (minimal/low/medium/high); empty = the model's default (high, slowest).
LEFTOVER_THINKING = os.getenv("LEFTOVER_THINKING", "").strip().lower()
# Image-editing model that draws synthetic "after the meal" photos for the evaluation.
LEFTOVER_IMAGE_MODEL = os.getenv("LEFTOVER_IMAGE_MODEL", "gemini-3.1-flash-image")

# --- Tray tag reader ---
# Default: same Gemini vision endpoint as leftovers (TAG_MODEL_URL empty -> GeminiTagBackend).
# Set TAG_MODEL_URL to switch back to an OpenAI-compatible self-hosted endpoint:
#   Local Ollama: TAG_MODEL_URL=http://localhost:11434/v1  TAG_MODEL=qwen3-vl:2b-instruct
#   Modal vLLM:   deploy/modal/tag_model.py (Qwen/Qwen3-VL-2B-Instruct)
TAG_MODEL_URL = os.getenv("TAG_MODEL_URL", "").strip()
TAG_MODEL = os.getenv("TAG_MODEL") or LEFTOVER_MODEL
TAG_MODEL_API_KEY = os.getenv("TAG_MODEL_API_KEY", "")
# Long enough to cover a Modal cold start when TAG_MODEL_URL points at vLLM on Modal.
TAG_MODEL_TIMEOUT = float(os.getenv("TAG_MODEL_TIMEOUT", "300"))
