"""QUARANTINE (ward-beta): delete everything app/api/ward.py created.

Encounters and Locations tagged urn:stoptusinapp:quarantine|ward-beta are deleted; tray Tasks that
pointed at them lose `location` / `encounter` and stay ordinary trays. Photos, Tasks and intake are kept.

  .venv/bin/python -m app.scripts.purge_ward_beta          # what would go
  .venv/bin/python -m app.scripts.purge_ward_beta --yes    # do it
"""

import sys

from app.api.ward import QUARANTINE_SEARCH
from app.tray import fhir_store as fs

KIND_ORDER = {"bd": 0, "ro": 1, "wa": 2}


def main(apply: bool) -> None:
    s = fs._session()
    encounters = fs._search(s, "Encounter", {"_tag": QUARANTINE_SEARCH, "_count": 1000})
    locations = fs._search(s, "Location", {"_tag": QUARANTINE_SEARCH, "_count": 1000})
    tasks = {t["id"]: t for e in encounters
             for t in fs._search(s, "Task", {"encounter": f"Encounter/{e['id']}", "_count": 1000})}
    print(f"{len(encounters)} Encounter, {len(locations)} Location, {len(tasks)} Task to unlink"
          f"{'' if apply else ' (dry run, pass --yes)'}")
    if not apply:
        return
    for t in tasks.values():
        body = {k: v for k, v in t.items() if k not in ("location", "encounter", "meta")}
        fs._write(s, "PUT", f"Task/{t['id']}", body)
    for e in encounters:
        fs._check(s.delete(fs._url(f"Encounter/{e['id']}")))
    kind = lambda loc: next((c.get("code") for c in (loc.get("physicalType") or {}).get("coding", [])), "")
    for loc in sorted(locations, key=lambda loc: KIND_ORDER.get(kind(loc), 0)):
        fs._check(s.delete(fs._url(f"Location/{loc['id']}")))
    print("done")


if __name__ == "__main__":
    main("--yes" in sys.argv[1:])
