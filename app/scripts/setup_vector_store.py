"""Gemini version of the kit's Tutorials/setup-scripts/setup_vector_store.py.

Recreates Diabetes.VectorStore (same table name and columns the kit's vector-search and
agent tutorials use) from the kit's sample texts and PDF papers, embedded with Gemini.
The kit itself is not modified.

    .venv/bin/python -m app.scripts.setup_vector_store
"""

import os
import sys
from pathlib import Path

import pymupdf
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app import config
from app.llm import embed

KIT = config.ROOT / "submodules" / "FHIR-AI-Hackathon-Kit" / "Tutorials"
PAPERS_DIR = KIT / "data" / "papers"

# Reuse the kit's sample texts without copying them (importing would run its OpenAI code).
_src = (KIT / "setup-scripts" / "setup_vector_store.py").read_text()
_ns: dict = {}
exec(_src[_src.index("diabetes_texts = ["): _src.index("]\n", _src.index("diabetes_texts = [")) + 2], _ns)
DIABETES_TEXTS: list[str] = _ns["diabetes_texts"]

splitter = RecursiveCharacterTextSplitter(
    chunk_size=1000, chunk_overlap=100, separators=[". ", " ", ""], keep_separator="end"
)

INSERT = "INSERT INTO Diabetes.VectorStore (Source, Text, Embedding) VALUES (?, ?, TO_VECTOR(?))"


def pdf_chunks(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        text = " ".join(page.get_text("text") for page in doc)
    return splitter.split_text(" ".join(text.split()))


def insert(cursor, source: str, texts: list[str]) -> None:
    for text, vec in zip(texts, embed(texts)):
        cursor.execute(INSERT, [source, text, str(vec)])


def main() -> None:
    conn = config.iris_connection("FHIRSERVER")
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS Diabetes.VectorStore")
    cur.execute(
        f"CREATE TABLE Diabetes.VectorStore (Source VARCHAR(100), Text VARCHAR(10000), "
        f"Embedding VECTOR(DOUBLE, {config.EMBEDDING_DIM}))"
    )

    print(f"Embedding {len(DIABETES_TEXTS)} sample texts with {config.EMBEDDING_MODEL}...")
    insert(cur, "Raw_text", DIABETES_TEXTS)

    for pdf in sorted(p for p in os.listdir(PAPERS_DIR) if p.endswith(".pdf")):
        chunks = pdf_chunks(PAPERS_DIR / pdf)
        print(f"  {pdf}: {len(chunks)} chunks")
        insert(cur, "../data/papers/" + pdf, chunks)  # same Source value the kit stores

    conn.commit()
    conn.close()
    print("Done. Diabetes.VectorStore is ready to search.")


if __name__ == "__main__":
    sys.exit(main())
