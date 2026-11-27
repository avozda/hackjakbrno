"""api service: the only thing the mobile app talks to.

Resolves wristband codes to FHIR Patients, stores tray photos in IRIS, and announces each
stored photo on Kafka (topic PLATE_PHOTO_TOPIC) for the inference service.

Run: `make services-up` (Docker) or `.venv/bin/uvicorn app.api.main:app --reload --port 8000`.
"""

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import config, events
from app.api import fhir

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

ALLOWED_TYPES = {"image/jpeg", "image/png"}


def sniff_image_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.fhir = fhir.client()
    app.state.producer = await events.start_producer()
    try:
        yield
    finally:
        await app.state.producer.stop()
        await app.state.fhir.aclose()


app = FastAPI(title="stoptusinapp api", lifespan=lifespan)


class ResolveRequest(BaseModel):
    code: str


class PatientOut(BaseModel):
    patient_id: str
    code: str


class PhotoOut(BaseModel):
    patient_id: str
    document_reference_id: str
    binary_id: str
    content_type: str
    size: int
    created_at: str


@app.exception_handler(fhir.FhirError)
async def fhir_error(_: Request, exc: fhir.FhirError):
    log.error("FHIR error: %s", exc)
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/v1/patients/resolve", response_model=PatientOut)
async def resolve_patient(body: ResolveRequest, request: Request):
    """Scanned wristband code -> Patient (created on first scan)."""
    code = body.code.strip()
    patient = await fhir.get_or_create_patient(request.app.state.fhir, code)
    log.info("wristband %s -> Patient/%s", code, patient["id"])
    return PatientOut(patient_id=patient["id"], code=code)


@app.post("/v1/patients/{patient_id}/photos", response_model=PhotoOut, status_code=201)
async def upload_photo(patient_id: str, request: Request, file: UploadFile = File(...)):
    """Multipart image upload -> Binary + DocumentReference in IRIS -> Kafka event."""
    data = await file.read(config.MAX_PHOTO_BYTES + 1)
    if len(data) > config.MAX_PHOTO_BYTES:
        raise HTTPException(413, f"Photo larger than {config.MAX_PHOTO_BYTES} bytes")
    if not data:
        raise HTTPException(422, "Empty file")
    # Trust the bytes, not the client's Content-Type (some devices send none).
    content_type = sniff_image_type(data)
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(415, f"Unsupported image type (client said {file.content_type or 'nothing'})")

    http = request.app.state.fhir
    patient = await fhir.get_patient(http, patient_id)
    if patient is None:
        raise HTTPException(404, f"Patient/{patient_id} not found")

    binary, document = await fhir.store_plate_photo(
        http, patient, data, content_type, file.filename or "plate.jpg"
    )
    out = PhotoOut(
        patient_id=patient_id,
        document_reference_id=document["id"],
        binary_id=binary["id"],
        content_type=content_type,
        size=len(data),
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    # Only ids go on the queue; consumers fetch the image from IRIS if they need it.
    event = {"type": "plate_photo.stored", **out.model_dump()}
    await request.app.state.producer.send_and_wait(config.PLATE_PHOTO_TOPIC, event, key=patient_id)
    log.info("stored %s -> published %s", f"DocumentReference/{document['id']}", config.PLATE_PHOTO_TOPIC)
    return out
