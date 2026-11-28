"""QUARANTINE (ward-beta): delete everything the removed ward-beta experiment (app/api/ward.py,
see git history) created. Kept on its own so it still runs after the code is gone.

Encounters and Locations tagged urn:stoptusinapp:quarantine|ward-beta are deleted; tray Tasks that
pointed at them lose `location` / `encounter` and stay ordinary trays. Photos, Tasks and intake are kept.

  .venv/bin/python -m app.scripts.purge_ward_beta          # what would go
  .venv/bin/python -m app.scripts.purge_ward_beta --yes    # do it
"""

import sys

from app.tray import fhir_store as fs

QUARANTINE_SEARCH = "urn:stoptusinapp:quarantine|ward-beta"
KIND_ORDER = {"bd": 0, "ro": 1, "wa": 2}


def search_all(s, rtype: str, params: dict) -> list[dict]:
    bundle = fs._check(s.get(fs._url(rtype), params=params))
    out = [e["resource"] for e in bundle.get("entry") or []]
    while nxt := next((link["url"] for link in bundle.get("link") or [] if link.get("relation") == "next"), None):
        bundle = fs._check(s.get(nxt))
        out += [e["resource"] for e in bundle.get("entry") or []]
    return out


def main(apply: bool) -> None:
    s = fs._session()
    encounters = search_all(s, "Encounter", {"_tag": QUARANTINE_SEARCH, "_count": 500})
    locations = search_all(s, "Location", {"_tag": QUARANTINE_SEARCH, "_count": 500})
    tasks = {t["id"]: t for e in encounters
             for t in search_all(s, "Task", {"encounter": f"Encounter/{e['id']}", "_count": 500})}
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
