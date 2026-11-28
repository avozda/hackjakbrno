"""Idempotent setup of InterSystems IRIS FHIR SQL Builder projection (`IntakeSQL.*`).

Projects FHIR R4 resources (Observation + component subtable, NutritionOrder, Flag, Patient)
into relational SQL tables in the FHIRSERVER namespace via IRIS's built-in FHIR SQL Builder
REST API (/csp/fhirsql/api/ui/v1), so population/ward analytics and kitchen waste reports can
be queried directly in SQL and joined with `Kitchen.Recipe` / `Kitchen.MealContext`.

Run standalone:
    .venv/bin/python -m app.scripts.setup_fhir_sql
"""

from __future__ import annotations

import time
from urllib.parse import urlparse

import requests

from app import config

CREDENTIAL_NAME = "FHIRSQLCreds"
REPO_NAME = "fhir-r4"
SPEC_NAME = "IntakeAnalyticsSpec"
PACKAGE_NAME = "IntakeSQL"


def _fhirsql_base() -> str:
    parsed = urlparse(config.FHIR_BASE_URL)
    return f"{parsed.scheme}://{parsed.netloc}/csp/fhirsql/api/ui/v1"


def _repo_endpoint() -> tuple[str, str, str]:
    parsed = urlparse(config.FHIR_BASE_URL)
    # From inside IRIS (FHIR SQL Builder runs server-side), localhost:52773 reaches its own web server.
    host = "localhost"
    port = str(config.IRIS_WEB_PORT or 52773)
    path = "/" + parsed.path.strip("/")
    return host, port, path


def _spec_payload(scan_id: int) -> dict:
    return {
        "scanId": scan_id,
        "name": SPEC_NAME,
        "description": "Meal intake observations, per-item components, nutrition orders, low-intake flags, and patients",
        "resources": [
            {
                "resourceType": "Observation",
                "columns": [
                    {"name": "Status", "type": "String", "path": "Observation.status", "index": True},
                    {"name": "Code", "type": "String", "path": "Observation.code.coding.code", "index": True},
                    {"name": "CodeSystem", "type": "String", "path": "Observation.code.coding.system"},
                    {"name": "SubjectRef", "type": "String", "path": "Observation.subject.reference", "index": True},
                    {"name": "EffectiveDateTime", "type": "String", "path": "Observation.effectiveDateTime"},
                    {"name": "EnergyPercent", "type": "%Double", "path": "Observation.valueQuantity.value"},
                    {"name": "Method", "type": "String", "path": "Observation.method.text"},
                    {"name": "InterpretationCode", "type": "String", "path": "Observation.interpretation.coding.code"},
                    {"name": "NoteText", "type": "String", "path": "Observation.note.text"},
                    {"name": "BasedOnRef", "type": "String", "path": "Observation.basedOn.reference"},
                ],
                "subTables": [
                    {
                        "name": "ObservationComponents",
                        "path": "Observation.component",
                        "columns": [
                            {"name": "CompSystem", "type": "String", "path": "code.coding.system"},
                            {"name": "CompCode", "type": "String", "path": "code.coding.code", "index": True},
                            {"name": "CompText", "type": "String", "path": "code.text"},
                            {"name": "CompValue", "type": "%Double", "path": "valueQuantity.value"},
                            {"name": "CompUnit", "type": "String", "path": "valueQuantity.unit"},
                        ],
                    }
                ],
            },
            {
                "resourceType": "NutritionOrder",
                "columns": [
                    {"name": "Status", "type": "String", "path": "NutritionOrder.status"},
                    {"name": "Intent", "type": "String", "path": "NutritionOrder.intent"},
                    {"name": "PatientRef", "type": "String", "path": "NutritionOrder.patient.reference", "index": True},
                    {"name": "OrderDate", "type": "String", "path": "NutritionOrder.dateTime"},
                    {"name": "DietCode", "type": "String", "path": "NutritionOrder.oralDiet.type.coding.code"},
                    {"name": "MealCode", "type": "String", "path": "NutritionOrder.oralDiet.schedule.code.coding.code"},
                ],
            },
            {
                "resourceType": "Flag",
                "columns": [
                    {"name": "Status", "type": "String", "path": "Flag.status", "index": True},
                    {"name": "SubjectRef", "type": "String", "path": "Flag.subject.reference", "index": True},
                    {"name": "Code", "type": "String", "path": "Flag.code.coding.code"},
                    {"name": "CodeText", "type": "String", "path": "Flag.code.text"},
                    {"name": "PeriodStart", "type": "String", "path": "Flag.period.start"},
                    {"name": "PeriodEnd", "type": "String", "path": "Flag.period.end"},
                ],
            },
            {
                "resourceType": "Patient",
                "columns": [
                    {"name": "WristbandCode", "type": "String", "path": "Patient.identifier.value", "index": True},
                    {"name": "WristbandSystem", "type": "String", "path": "Patient.identifier.system"},
                ],
            },
        ],
    }


def _check(r: requests.Response, label: str):
    if r.status_code >= 400:
        raise RuntimeError(f"FHIR SQL Builder {label} failed: HTTP {r.status_code} {r.text[:400]}")
    return r.json() if r.content else {}


def ensure_projection(timeout: float = 120.0, recreate: bool = True) -> dict:
    """Create or update the IntakeSQL FHIR SQL Builder projection. Safe to run repeatedly.
    recreate=False (deploys) keeps an existing projection, so the analytics tables are not dropped and
    rebuilt on every deploy; run `make fhir-sql` after changing the columns."""
    s = requests.Session()
    s.auth = (config.IRIS_USERNAME, config.IRIS_PASSWORD)
    s.headers.update({"Content-Type": "application/json", "Accept": "application/json"})
    base = _fhirsql_base()

    if not recreate:
        current = next((x for x in _check(s.get(f"{base}/projection/"), "list projections")
                        if x.get("packageName") == PACKAGE_NAME), None)
        if current:
            print(f"FHIR SQL Builder projection {PACKAGE_NAME}.* already there (id={current['id']})", flush=True)
            return current

    # 1. Credential
    creds = _check(s.get(f"{base}/credentials/"), "list credentials")
    if not any(c.get("systemName") == CREDENTIAL_NAME for c in creds):
        _check(s.post(f"{base}/credentials", json={
            "systemName": CREDENTIAL_NAME,
            "username": config.IRIS_USERNAME,
            "password": config.IRIS_PASSWORD,
        }), "create credentials")

    # 2. FHIR Repository registration
    host, port, repo_url = _repo_endpoint()
    repos = _check(s.get(f"{base}/fhirrepository/"), "list repositories")
    repo = next((x for x in repos if x.get("name") == REPO_NAME), None)
    if not repo:
        repos = _check(s.post(f"{base}/fhirrepository", json={
            "name": REPO_NAME,
            "hostname": host,
            "port": port,
            "credentialsId": CREDENTIAL_NAME,
            "sslConfig": "",
            "urlPrefix": "",
            "repositoryURL": repo_url,
        }), "create repository")
        repo = next(x for x in repos if x.get("name") == REPO_NAME)
    repo_id = repo["id"]

    # 3. Completed Analysis (reuse latest completed analysis for this repo, or launch a new one)
    analyses = _check(s.get(f"{base}/analysis/"), "list analyses")
    completed = [a for a in analyses if a.get("fhirRepositoryId") == repo_id
                 and str(a.get("status", "")).lower() == "completed"]
    if completed:
        scan_id = completed[-1]["id"]
    else:
        created = _check(s.post(f"{base}/analysis", json={
            "fhirRepositoryId": repo_id,
            "selectivityPercentage": 100,
        }), "launch analysis")
        scan_id = (created[-1] if isinstance(created, list) else created)["id"]
        deadline = time.monotonic() + timeout
        while True:
            st = _check(s.get(f"{base}/analysis", params={"ID": scan_id}), "poll analysis")
            status = str(st.get("status", "")).lower()
            if status == "completed":
                break
            if status in ("error", "failed"):
                raise RuntimeError(f"FHIR SQL Builder analysis {scan_id} failed: {st}")
            if time.monotonic() > deadline:
                raise RuntimeError(f"FHIR SQL Builder analysis {scan_id} timed out")
            time.sleep(1.0)

    # 4. Transform specification
    specs = _check(s.get(f"{base}/transformspec/"), "list specs")
    existing_spec = next((x for x in specs if x.get("name") == SPEC_NAME), None)
    payload = _spec_payload(scan_id)
    if existing_spec:
        spec_id = existing_spec["id"]
        _check(s.put(f"{base}/transformspec", params={"ID": spec_id}, json={**payload, "id": spec_id}),
               "update spec")
    else:
        created = _check(s.post(f"{base}/transformspec", json=payload), "create spec")
        spec_id = next(x["id"] for x in created if x.get("name") == SPEC_NAME)

    # 5. Projection (recreate if needed so schema updates always compile cleanly)
    projections = _check(s.get(f"{base}/projection/"), "list projections")
    existing_proj = next((x for x in projections if x.get("packageName") == PACKAGE_NAME), None)
    if existing_proj:
        _check(s.delete(f"{base}/projection", params={"ID": existing_proj["id"]}), "delete old projection")
    created_projs = _check(s.post(f"{base}/projection", json={
        "fhirRepositoryId": repo_id,
        "specificationId": spec_id,
        "packageName": PACKAGE_NAME,
    }), "create projection")
    proj = next(x for x in created_projs if x.get("packageName") == PACKAGE_NAME)
    print(f"FHIR SQL Builder projection {PACKAGE_NAME}.* active (id={proj['id']}, spec={spec_id})", flush=True)
    return proj


def main() -> None:
    ensure_projection()


if __name__ == "__main__":
    main()
