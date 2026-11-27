"""FastAPI for the mobile app. Runs on the hospital server; photos are processed in memory and
not stored.

    .venv/Scripts/python.exe -m uvicorn app.vision.api:app --host 0.0.0.0 --port 8000

POST /analyze  multipart: before, after (JPEG/PNG), date (YYYY-MM-DD), meal (Sn|Ob|Ve|...), diet (label)
GET  /menu     ?date=&meal=&diet=   components the tray should carry
"""

from __future__ import annotations

from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from app.vision import menu, pipeline

app = FastAPI(title="Kolik toho pacient snědl – vision")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/menu")
def get_menu(date: str, meal: str, diet: str) -> list[dict[str, object]]:
    comps = menu.components(date, meal, diet)
    if not comps:
        raise HTTPException(404, "Pro tento den, jídlo a dietu není v jídelníčku nic.")
    return [c.__dict__ for c in comps]


@app.post("/analyze")
async def analyze(
    before: Annotated[UploadFile, File()],
    after: Annotated[UploadFile, File()],
    date: Annotated[str, Form()],
    meal: Annotated[str, Form()],
    diet: Annotated[str, Form()],
) -> dict[str, object]:
    comps = menu.components(date, meal, diet)
    if not comps:
        raise HTTPException(404, "Pro tento den, jídlo a dietu není v jídelníčku nic.")
    try:
        b = pipeline.load_rgb(await before.read())
        a = pipeline.load_rgb(await after.read())
    except ValueError as e:
        raise HTTPException(400, f"Neplatná fotka: {e}") from e
    return pipeline.analyze(b, a, comps).to_dict()
