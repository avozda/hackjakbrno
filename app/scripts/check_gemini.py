"""Smoke test: lists models your key can use, then calls the configured chat + embedding models.

    .venv/bin/python -m app.scripts.check_gemini
"""

from google import genai

from app import config
from app.llm import chat_model, embed_query, _require_key

client = genai.Client(api_key=_require_key())
names = [m.name.removeprefix("models/") for m in client.models.list()]
print("Gemini models available:", ", ".join(n for n in names if "gemini" in n))
for want in (config.CHAT_MODEL, config.EMBEDDING_MODEL):
    print(f"  {want}: {'OK' if want in names else 'NOT FOUND - pick one from the list and set it in .env'}")

print("Chat:", chat_model().invoke("Reply with just: pong").text)
print("Embedding dims:", len(embed_query("hello")), f"(expected {config.EMBEDDING_DIM})")
