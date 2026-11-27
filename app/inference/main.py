"""inference service: consumes stored-photo events from Kafka and runs the model on them.

For now it logs the ids and the (placeholder) estimate. It also exposes the model over HTTP
for direct testing: `POST /v1/estimate`.

Run: `make services-up` (Docker) or `.venv/bin/uvicorn app.inference.main:app --reload --port 8001`.
"""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI

from app import config, events
from app.inference.model import PlaceholderModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("inference")

model = PlaceholderModel()


async def handle_photo_event(event: dict[str, Any]) -> None:
    log.info(
        "received %s patient=%s document_reference=%s binary=%s",
        event.get("type"),
        event.get("patient_id"),
        event.get("document_reference_id"),
        event.get("binary_id"),
    )
    estimate = model.predict(event)
    log.info("estimate for DocumentReference/%s: %s", event.get("document_reference_id"), estimate)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(
        events.consume(config.PLATE_PHOTO_TOPIC, config.INFERENCE_GROUP_ID, handle_photo_event)
    )
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="stoptusinapp inference", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "model": model.name}


@app.post("/v1/estimate")
async def estimate(request: dict[str, Any]):
    """Run the model directly on any JSON input (the placeholder ignores it)."""
    return model.predict(request)
