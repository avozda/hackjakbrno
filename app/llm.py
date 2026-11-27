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


@lru_cache(maxsize=1)
def embeddings() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model=config.EMBEDDING_MODEL,
        google_api_key=_require_key(),
        output_dimensionality=config.EMBEDDING_DIM,
    )


def _with_rate_limit_retry(fn, *args, attempts: int = 8, **kwargs):
    """Call fn, sleeping and retrying when Gemini returns 429 (free tier: ~100 embed requests/min)."""
    for attempt in range(attempts):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # langchain wraps the API error; match on its text
            msg = str(e)
            if "RESOURCE_EXHAUSTED" not in msg or attempt == attempts - 1:
                raise
            m = re.search(r"retry in ([\d.]+)s", msg)
            wait = float(m.group(1)) + 1 if m else 2**attempt * 5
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
