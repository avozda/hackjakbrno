"""api service: the only thing the mobile app talks to.

Resolves wristband codes to FHIR Patients, stores tray photos in IRIS and reads each photo's
tray tag in the background (app/api/tray.py); the app polls GET /v1/photos/{id}/tray.
An after-meal photo of the same tray is compared with it in the background (app/api/leftovers.py);
the app polls GET /v1/photos/{after}/leftovers and the nurse confirms with PUT.

Run: `make api` locally, or the Dockerfile on Railway (see docs/deploy.md).
"""

import asyncio
import hmac
import importlib
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import config
from app.api import analytics, fhir, leftovers, tray

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")

ALLOWED_TYPES = {"image/jpeg", "image/png"}


FAKE_FLAGS = {"different-tray", "unsure"}
FAKE_AT_MAX_DAYS = 21


def fake_ai(request: Request) -> dict | None:
    """X-Fake-AI: 1 (+ optional X-Fake-Tag: 3/Ob/2026-11-23 or 3/Ob/* for any menu day, X-Fake-Left: 0.5,0,1): skip the model.

    For simulating a longer stay and edge cases (debug menu), also optional: X-Fake-At (ISO time
    the intake Observation is dated, e.g. 2026-11-21T12:00:00+01:00) and X-Fake-Flags
    (comma-separated: different-tray, unsure).
    """
    if not config.ALLOW_FAKE_AI or request.headers.get("x-fake-ai", "").strip().lower() not in ("1", "true"):
        return None
    # With FAKE_AI_KEY set, a fake request without the key is refused (not silently sent to the
    # real model, which would cost model calls for a test photo).
    if config.FAKE_AI_KEY and not hmac.compare_digest(request.headers.get("x-fake-ai-key", "").strip(), config.FAKE_AI_KEY):
        raise HTTPException(403, "X-Fake-AI needs a valid X-Fake-AI-Key")
    spec: dict = {}
    if request.headers.get("x-fake-tag"):
        spec["tag"] = request.headers["x-fake-tag"].strip()
    if request.headers.get("x-fake-left"):
        try:
            spec["left"] = [float(x) for x in request.headers["x-fake-left"].split(",") if x.strip()]
        except ValueError:
            raise HTTPException(422, "X-Fake-Left: comma-separated fractions, e.g. 0.5,0,1")
    if request.headers.get("x-fake-at"):
        try:
            at = datetime.fromisoformat(request.headers["x-fake-at"].strip())
        except ValueError:
            raise HTTPException(422, "X-Fake-At: ISO date-time, e.g. 2026-11-21T12:00:00+01:00")
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        # Only a simulated past stay: a future date would stay "the newest meal" for good and pin the
        # low-intake rule (last 3 meals).
        if not now - timedelta(days=FAKE_AT_MAX_DAYS) <= at <= now + timedelta(minutes=5):
            raise HTTPException(422, f"X-Fake-At: within the last {FAKE_AT_MAX_DAYS} days, not in the future")
        spec["at"] = at.isoformat(timespec="seconds")
    if request.headers.get("x-fake-flags"):
        flags = {f.strip() for f in request.headers["x-fake-flags"].split(",") if f.strip()}
        if flags - FAKE_FLAGS:
            raise HTTPException(422, f"X-Fake-Flags: any of {', '.join(sorted(FAKE_FLAGS))}")
        spec["flags"] = sorted(flags)
    return spec


def sniff_image_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


async def resume_unfinished_tasks() -> None:
    """Re-run tray and leftovers Tasks a previous api process left unfinished."""
    for module in (tray, leftovers):
        try:
            ids = await asyncio.to_thread(module.unfinished_task_ids)
        except Exception as exc:  # IRIS not up yet: not fatal, new uploads still work
            log.warning("could not look for unfinished %s tasks: %s", module.__name__, exc)
            continue
        for task_id in ids:
            log.info("resuming Task/%s", task_id)
            await asyncio.to_thread(module.process_task, task_id)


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
# The web build of the app (Railway `web` service) calls the api from another origin. No cookies are
# used, so any origin is fine; CORS_ORIGINS (comma-separated) narrows it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

from app.api import patients  # noqa: E402  the nurse's recent-patient list

app.include_router(patients.router)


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


class LeftoverStatus(BaseModel):
    status: str  # FHIR Task.status of the leftover estimate
    task_id: str | None = None
    updated_at: str | None = None
    result: dict | None = None  # items (fraction_left, confidence, eaten nutrients), intake, warnings
    error: str | None = None


class AfterPhotoOut(BaseModel):
    patient_id: str
    before_document_reference_id: str
    document_reference_id: str
    size: int
    created_at: str
    leftovers: LeftoverStatus


class OpenTrayOut(BaseModel):
    before_document_reference_id: str | None = None
    tray: TrayStatus | None = None


class CorrectionIn(BaseModel):
    fractions_left: list[float]  # one per item, in the order of result.items


class DiscardIn(BaseModel):
    retake: Literal["after", "before"] = "after"  # which photo was wrong


@app.exception_handler(fhir.FhirError)
async def fhir_error(_: Request, exc: fhir.FhirError):
    log.error("FHIR error: %s", exc)
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


def _meal_context_info() -> tuple[int, str]:
    """(rows, source) of the kitchen meal context (IRIS Kitchen.MealContext, or CSV fallback)."""
    try:
        mod = importlib.import_module("app.vision.menu")
        return int(mod.context_size()), str(mod.context_source())
    except Exception:
        return 0, "none"


@app.get("/health")
async def health():
    # commit: set by Railway on deploys from GitHub (absent locally and after `railway up`).
    commit = os.getenv("RAILWAY_GIT_COMMIT_SHA", "").strip()[:7] or None
    rows, source = _meal_context_info()
    return {"status": "ok", "commit": commit, "meal_context_rows": rows, "meal_context_source": source,
            "fake_ai": config.ALLOW_FAKE_AI, "fake_stay": config.ALLOW_FAKE_AI,
            "fake_ai_key": bool(config.FAKE_AI_KEY)}


@app.post("/v1/patients/resolve", response_model=PatientOut)
async def resolve_patient(body: ResolveRequest, request: Request):
    """Scanned wristband code -> Patient (created on first scan)."""
    code = body.code.strip()
    patient = await fhir.get_or_create_patient(request.app.state.fhir, code)
    log.info("wristband %s -> Patient/%s", code, patient["id"])
    return PatientOut(patient_id=patient["id"], code=code)


async def read_photo(file: UploadFile) -> tuple[bytes, str]:
    data = await file.read(config.MAX_PHOTO_BYTES + 1)
    if len(data) > config.MAX_PHOTO_BYTES:
        raise HTTPException(413, f"Photo larger than {config.MAX_PHOTO_BYTES} bytes")
    if not data:
        raise HTTPException(422, "Empty file")
    # Trust the bytes, not the client's Content-Type (some devices send none).
    content_type = sniff_image_type(data)
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(415, f"Unsupported image type (client said {file.content_type or 'nothing'})")
    return data, content_type


@app.post("/v1/patients/{patient_id}/photos", response_model=PhotoOut, status_code=201)
async def upload_photo(
    patient_id: str, request: Request, background: BackgroundTasks, file: UploadFile = File(...)
):
    """Multipart image upload -> Binary + DocumentReference + Task in IRIS; tag read in background."""
    data, content_type = await read_photo(file)

    http = request.app.state.fhir
    patient = await fhir.get_patient(http, patient_id)
    if patient is None:
        raise HTTPException(404, f"Patient/{patient_id} not found")

    binary, document = await fhir.store_plate_photo(
        http, patient, data, content_type, file.filename or "plate.jpg"
    )
    fake = fake_ai(request)
    task = await fhir.create_tray_task(http, patient_id, document["id"], fake=fake)
    background.add_task(tray.process_task, task["id"])
    log.info("stored DocumentReference/%s, queued Task/%s%s", document["id"], task["id"], " (fake-ai)" if fake is not None else "")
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


# --- After-meal photo -> leftovers ------------------------------------------------------------


@app.get("/v1/patients/{patient_id}/open-tray", response_model=OpenTrayOut)
async def open_tray(patient_id: str, request: Request):
    """Newest menu-matched before photo of this patient that has no after photo yet (or nulls)."""
    http = request.app.state.fhir
    if await fhir.get_patient(http, patient_id) is None:
        raise HTTPException(404, f"Patient/{patient_id} not found")
    trays, lefts = await asyncio.gather(fhir.patient_tasks(http, patient_id, fhir.TASK_CODE),
                                        fhir.patient_tasks(http, patient_id, fhir.LEFTOVERS_CODE))
    task = leftovers.pick_open_tray(trays, lefts)
    if task is None:
        return OpenTrayOut()
    return OpenTrayOut(before_document_reference_id=task["focus"]["reference"].split("/")[-1],
                       tray=TrayStatus(**tray.task_view(task)))


@app.post("/v1/photos/{before_document_reference_id}/after", response_model=AfterPhotoOut, status_code=201)
async def upload_after_photo(
    before_document_reference_id: str, request: Request, background: BackgroundTasks, file: UploadFile = File(...)
):
    """After-meal photo of a tray whose before photo was matched to the menu; leftovers estimated in background."""
    data, content_type = await read_photo(file)
    http = request.app.state.fhir
    before_task = await fhir.get_tray_task(http, before_document_reference_id)
    if before_task is None:
        raise HTTPException(404, f"No tray job for DocumentReference/{before_document_reference_id}")
    match = tray.task_view(before_task).get("result")
    if before_task.get("status") != "completed" or not match:
        raise HTTPException(409, "The before photo is still being read; try again in a moment")
    if not match.get("recipes"):
        raise HTTPException(409, "The before photo was not matched to menu items")
    patient_id = before_task["for"]["reference"].split("/")[-1]
    patient = await fhir.get_patient(http, patient_id)
    if patient is None:
        raise HTTPException(404, f"Patient/{patient_id} not found")

    _, document = await fhir.store_plate_photo(http, patient, data, content_type, file.filename or "after.jpg",
                                               after_of=before_document_reference_id)
    task = await fhir.create_leftovers_task(http, patient_id, document["id"], before_document_reference_id,
                                            fake=fake_ai(request))
    background.add_task(leftovers.process_task, task["id"])
    log.info("stored after photo DocumentReference/%s, queued Task/%s", document["id"], task["id"])
    return AfterPhotoOut(
        patient_id=patient_id,
        before_document_reference_id=before_document_reference_id,
        document_reference_id=document["id"],
        size=len(data),
        created_at=datetime.now(timezone.utc).isoformat(),
        leftovers=LeftoverStatus(**leftovers.task_view(task)),
    )


@app.get("/v1/photos/{document_reference_id}/leftovers", response_model=LeftoverStatus)
async def leftovers_status(document_reference_id: str, request: Request):
    """Poll until status is completed (result) or failed (error)."""
    task = await fhir.get_leftovers_task(request.app.state.fhir, document_reference_id)
    if task is None:
        raise HTTPException(404, f"No leftovers job for DocumentReference/{document_reference_id}")
    return LeftoverStatus(**leftovers.task_view(task))


@app.put("/v1/photos/{document_reference_id}/leftovers", response_model=LeftoverStatus)
async def correct_leftovers(document_reference_id: str, body: CorrectionIn):
    """Nurse-confirmed fraction left per item: recomputes intake and finalises the Observation."""
    try:
        data = await asyncio.to_thread(leftovers.correct, document_reference_id, body.fractions_left)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return LeftoverStatus(status="completed", result=data)


@app.post("/v1/photos/{document_reference_id}/discard")
async def discard_after_photo(document_reference_id: str, body: DiscardIn):
    """Wrong tray: drop this after photo's estimate (and with retake=before also the before photo)."""
    try:
        return await asyncio.to_thread(leftovers.discard, document_reference_id, body.retake == "before")
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/v1/photos/{document_reference_id}/image")
async def photo_image(document_reference_id: str, request: Request):
    """The stored photo itself (the app shows the before photo as a framing guide)."""
    found = await fhir.get_photo(request.app.state.fhir, document_reference_id)
    if found is None:
        raise HTTPException(404, f"DocumentReference/{document_reference_id} not found")
    data, content_type = found
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/v1/patients/{patient_id}/intake")
async def patient_intake(patient_id: str):
    """Daily eaten energy/protein and the low-intake flag from the patient's intake Observations."""
    from app.tray import fhir_store

    def _load():
        s = fhir_store._session()
        return fhir_store.intake_observations(patient_id, s), fhir_store.get_low_intake_flag(patient_id, s)

    observations, flag = await asyncio.to_thread(_load)
    return leftovers.intake_summary(observations, flag=flag)


@app.get("/v1/analytics/kitchen-waste")
async def kitchen_waste(limit: int = 50):
    """Per-dish leftover share across all patients (FHIR SQL Builder IntakeSQL.* JOIN Kitchen.*)."""
    return {"source": "IRIS FHIR SQL Builder (IntakeSQL.* JOIN Kitchen.*)",
            "dishes": await asyncio.to_thread(analytics.kitchen_waste_summary, None, limit)}


@app.get("/v1/analytics/ward")
async def ward_analytics():
    """Ward-wide intake overview & active low-intake FHIR Flags (FHIR SQL Builder IntakeSQL.*)."""
    return await asyncio.to_thread(analytics.ward_overview)


@app.get("/v1/analytics/alerts")
async def alert_analytics(limit: int = 50):
    """Low-intake clinical alert log written by IRIS Interoperability (Stoptusin.AlertOperation)."""
    return {"source": "IRIS Interoperability (Stoptusin.AlertLog)",
            "alerts": await asyncio.to_thread(analytics.alert_history, None, limit)}
