"""api service: the only thing the mobile app talks to.

Resolves wristband codes to FHIR Patients, stores tray photos in IRIS and reads each photo's
tray tag in the background (app/api/tray.py); the app polls GET /v1/photos/{id}/tray.

Run: `make api` locally, or the Dockerfile on Railway (see docs/deploy.md).
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import config
from app.api import fhir, tray

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

ALLOWED_TYPES = {"image/jpeg", "image/png"}


def sniff_image_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


async def resume_unfinished_tasks() -> None:
    """Re-run tray Tasks a previous api process left unfinished."""
    try:
        ids = await asyncio.to_thread(tray.unfinished_task_ids)
    except Exception as exc:  # IRIS not up yet: not fatal, new uploads still work
        log.warning("could not look for unfinished tray tasks: %s", exc)
        return
    for task_id in ids:
        log.info("resuming Task/%s", task_id)
        await asyncio.to_thread(tray.process_task, task_id)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.fhir = fhir.client()
    resume = asyncio.create_task(resume_unfinished_tasks())
    try:
        yield
    finally:
        resume.cancel()
        await app.state.fhir.aclose()


app = FastAPI(title="stoptusinapp api", lifespan=lifespan)


class ResolveRequest(BaseModel):
    code: str


class PatientOut(BaseModel):
    patient_id: str
    code: str


class TrayStatus(BaseModel):
    status: str  # FHIR Task.status: requested | in-progress | completed | failed
    task_id: str | None = None
    updated_at: str | None = None
    result: dict | None = None  # tray match once completed (tag, recipes, totals, warnings)
    error: str | None = None


class PhotoOut(BaseModel):
    patient_id: str
    document_reference_id: str
    binary_id: str
    content_type: str
    size: int
    created_at: str
    tray: TrayStatus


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
async def upload_photo(
    patient_id: str, request: Request, background: BackgroundTasks, file: UploadFile = File(...)
):
    """Multipart image upload -> Binary + DocumentReference + Task in IRIS; tag read in background."""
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
    task = await fhir.create_tray_task(http, patient_id, document["id"])
    background.add_task(tray.process_task, task["id"])
    log.info("stored DocumentReference/%s, queued Task/%s", document["id"], task["id"])
    return PhotoOut(
        patient_id=patient_id,
        document_reference_id=document["id"],
        binary_id=binary["id"],
        content_type=content_type,
        size=len(data),
        created_at=datetime.now(timezone.utc).isoformat(),
        tray=TrayStatus(**tray.task_view(task)),
    )


@app.get("/v1/photos/{document_reference_id}/tray", response_model=TrayStatus)
async def tray_status(document_reference_id: str, request: Request):
    """Poll until status is completed (result) or failed (error)."""
    task = await fhir.get_tray_task(request.app.state.fhir, document_reference_id)
    if task is None:
        raise HTTPException(404, f"No tray job for DocumentReference/{document_reference_id}")
    return TrayStatus(**tray.task_view(task))
