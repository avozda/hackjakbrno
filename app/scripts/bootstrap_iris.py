"""Prepare a fresh IRIS for the api: FHIR R4 endpoint + Kitchen.* menu tables. Idempotent.

Runs as the api's Railway pre-deploy command (railway.json), so every deploy checks the
database first; locally `make iris-up kitchen` does the same job. Talks to IRIS over the
superserver port only (native API + DB-API), so it works from any container that can reach it.
Ported from the kit's docker-iris-fhir/fhir_server_setup_native.py (the submodule is not
in the api image).
"""

import time
import urllib.request
from base64 import b64encode

import iris

from app import config
from app.scripts import load_kitchen, setup_fhir_sql, setup_iris_interop

FHIR_ENDPOINT = "/" + config.FHIR_BASE_URL.split("://", 1)[1].split("/", 1)[1].strip("/")  # /fhir/r4
STRATEGY = "HS.FHIRServer.Storage.JsonAdvSQL.InteractionsStrategy"
METADATA = "hl7.fhir.r4.core@4.0.1"


def connect(namespace: str):
    conn = iris.createConnection(config.IRIS_HOST, config.IRIS_PORT, namespace,
                                 config.IRIS_USERNAME, config.IRIS_PASSWORD)
    return conn, iris.createIRIS(conn)


def wait_for_iris(timeout: float = 600) -> None:
    start = time.monotonic()
    while True:
        try:
            conn, _ = connect("%SYS")
            conn.close()
            print(f"IRIS reachable at {config.IRIS_HOST}:{config.IRIS_PORT}", flush=True)
            return
        except Exception as exc:
            if time.monotonic() - start > timeout:
                raise SystemExit(f"IRIS not reachable after {timeout:.0f}s: {exc}")
            print(f"waiting for IRIS ({exc})", flush=True)
            time.sleep(5)


def ensure_fhir_server() -> None:
    ns = config.FHIR_NAMESPACE
    conn, irispy = connect("HSLIB")
    try:
        if not irispy.classMethodBoolean("%SYS.Namespace", "Exists", ns):
            print(f"creating namespace {ns} (takes a few minutes)", flush=True)
            irispy.classMethodVoid("HS.Util.Installer.Foundation", "Install", ns)
    finally:
        conn.close()

    conn, irispy = connect(ns)
    try:
        if irispy.classMethodBoolean("HS.FHIRServer.ServiceInstance", "ExistsByUrl", FHIR_ENDPOINT):
            print(f"FHIR endpoint {FHIR_ENDPOINT} exists", flush=True)
            return
        print(f"installing FHIR endpoint {FHIR_ENDPOINT}", flush=True)
        irispy.classMethodVoid("HS.FHIRServer.Installer", "InstallNamespace")
        irispy.classMethodVoid("HS.FHIRServer.Installer", "InstallInstance", FHIR_ENDPOINT, STRATEGY, METADATA)
    finally:
        conn.close()


def check_fhir_http() -> None:
    req = urllib.request.Request(
        config.FHIR_BASE_URL.rstrip("/") + "/metadata",
        headers={"Accept": "application/fhir+json",
                 "Authorization": "Basic " + b64encode(f"{config.IRIS_USERNAME}:{config.IRIS_PASSWORD}".encode()).decode()},
    )
    with urllib.request.urlopen(req, timeout=120) as res:
        print(f"GET {config.FHIR_BASE_URL}metadata -> HTTP {res.status}", flush=True)


def main() -> None:
    wait_for_iris()
    ensure_fhir_server()
    check_fhir_http()
    load_kitchen.main(only_if_missing=True)
    # Extras on top of the FHIR server (alert production, analytics tables): the api works without
    # them, so a failure here must not block the deploy.
    for label, step in (("interoperability production", setup_iris_interop.ensure_interop_production),
                        ("FHIR SQL projection", lambda: setup_fhir_sql.ensure_projection(recreate=False))):
        try:
            step()
        except Exception as exc:
            print(f"WARNING: {label} setup failed, continuing without it: {exc!r}", flush=True)
    print("IRIS bootstrap done", flush=True)


if __name__ == "__main__":
    main()
