"""Gemini chat model + embeddings, configured from the root .env.

    from app.llm import chat_model, embed, embed_query

    agent = create_agent(model=chat_model(), tools=[...])
    vectors = embed(["text one", "text two"])        # for storing documents
    q = embed_query("what lowers blood glucose?")     # for searching

Store vectors in IRIS with  INSERT ... VALUES (..., TO_VECTOR(?))  passing str(vector),
in a  VECTOR(DOUBLE, EMBEDDING_DIM)  column, and search with VECTOR_COSINE.
"""

import re
import sys
import time
from functools import lru_cache

from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app import config


def _require_key() -> str:
    if not config.GOOGLE_API_KEY or config.GOOGLE_API_KEY == "replace-me":
        raise RuntimeError("Set GOOGLE_API_KEY in .env (get one at https://aistudio.google.com/apikey)")
    return config.GOOGLE_API_KEY


def chat_model(model: str | None = None, **kwargs) -> ChatGoogleGenerativeAI:
    """LangChain chat model; pass straight to langchain.agents.create_agent(model=...)."""
    return ChatGoogleGenerativeAI(model=model or config.CHAT_MODEL, google_api_key=_require_key(), **kwargs)


PROVIDERS = ("google_genai", "openai", "anthropic", "ollama")


def vision_model(spec: str | None = None, **kwargs):
    """Chat model for image tasks. `spec` is a Gemini model name, or "<provider>:<model>"
    (openai, anthropic, ollama, google_genai) for another LangChain provider."""
    spec = spec or config.LEFTOVER_MODEL
    provider, _, name = spec.partition(":")
    if name and provider in PROVIDERS and provider != "google_genai":
        from langchain.chat_models import init_chat_model

        return init_chat_model(name, model_provider=provider, **kwargs)
    return chat_model(name if provider == "google_genai" and name else spec, **kwargs)


def invoke_with_retry(runnable, *args, **kwargs):
    """runnable.invoke(...) that waits out short Gemini rate limits (429 bursts); daily quotas fail at once."""
    return _with_rate_limit_retry(runnable.invoke, *args, attempts=3, **kwargs)


@lru_cache(maxsize=1)
def embeddings() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model=config.EMBEDDING_MODEL,
        google_api_key=_require_key(),
        output_dimensionality=config.EMBEDDING_DIM,
    )


MAX_RETRY_WAIT = 300  # seconds; a longer server-requested wait means a quota, not a burst limit


def _retry_delay(msg: str) -> float | None:
    """Seconds Gemini asks us to wait: RetryInfo 'retryDelay': '46808s', or 'retry in 13h8.2s' / '54.1s'."""
    m = re.search(r"'retryDelay': '([\d.]+)s'", msg)
    if m:
        return float(m.group(1))
    m = re.search(r"retry in ((?:[\d.]+h)?(?:[\d.]+m(?!s))?(?:[\d.]+s)?)", msg)
    if not m or not m.group(1):
        return None
    units = {"h": 3600, "m": 60, "s": 1}
    return sum(float(n) * units[u] for n, u in re.findall(r"([\d.]+)([hms])", m.group(1)))


def _with_rate_limit_retry(fn, *args, attempts: int = 8, **kwargs):
    """Call fn, sleeping and retrying when Gemini returns 429 (free tier: ~100 embed requests/min).

    Daily quotas (free tier: 1000 embed requests/day per model) fail immediately: waiting can't help.
    """
    for attempt in range(attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # langchain wraps the API error; match on its text
            msg = str(e)
            if "RESOURCE_EXHAUSTED" not in msg or attempt == attempts - 1:
                raise
            delay = _retry_delay(msg)
            if "PerDay" in msg or (delay is not None and delay > MAX_RETRY_WAIT):
                hours = f" (resets in ~{delay / 3600:.1f} h)" if delay else ""
                raise RuntimeError(
                    f"Gemini quota exhausted{hours}. Use another key/model in .env or wait. Details: {msg[:300]}"
                ) from e
            wait = delay + 1 if delay is not None else 2**attempt * 5
            print(f"  Gemini rate limit hit, waiting {wait:.0f}s...", file=sys.stderr)
            time.sleep(wait)


def embed(texts: list[str], batch_size: int = 50) -> list[list[float]]:
    """Embed documents/chunks for storage. Batches and waits out free-tier rate limits."""
    out: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        out += _with_rate_limit_retry(
            embeddings().embed_documents, texts[i : i + batch_size], task_type="RETRIEVAL_DOCUMENT"
        )
    return out


def embed_query(text: str) -> list[float]:
    """Embed a search query (uses the query-side task type for better retrieval)."""
    return _with_rate_limit_retry(embeddings().embed_query, text, task_type="RETRIEVAL_QUERY")
