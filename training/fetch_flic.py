"""Download the FLIC dataset (Food Leftovers In Canteens, CC BY 4.0) into data/flic/.

    .venv/Scripts/python.exe -I training/fetch_flic.py [--dest data/flic] [--from-local <folder>]

Re-runnable: files that already exist with a non-zero size are skipped. --from-local copies
files from an earlier partial download first (e.g. ../projects/datasety/flic), so only the
rest is fetched from Google Drive.

Source: https://drive.google.com/drive/folders/1IGCjr7y-_zsZfHTsL4CyxdkspTp8Uhnt
Paper:  Piccoli et al., Applied Sciences 2026, 16(11):5465, doi 10.3390/app16115465
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT_FOLDER = "1IGCjr7y-_zsZfHTsL4CyxdkspTp8Uhnt"
LIST_URL = "https://drive.google.com/embeddedfolderview?id={id}"
FILE_URL = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"
ENTRY = re.compile(
    r'href="https://drive\.google\.com/(file/d/|drive/folders/)([\w-]+)[^"]*"[^>]*>.*?flip-entry-title">([^<]+)<',
    re.S,
)
SAFE_NAME = re.compile(r"^[\w.\-]+$")


def list_folder(session: requests.Session, folder_id: str) -> list[tuple[str, str, bool]]:
    html = session.get(LIST_URL.format(id=folder_id), timeout=60).text
    return [(fid, name, kind == "drive/folders/") for kind, fid, name in ENTRY.findall(html)]


def plan(session: requests.Session) -> list[tuple[str, Path]]:
    """(drive file id, relative path) for every file in the dataset."""
    out: list[tuple[str, Path]] = []
    for fid, name, is_folder in list_folder(session, ROOT_FOLDER):
        if not SAFE_NAME.match(name):
            raise ValueError(f"unexpected name in Drive listing: {name!r}")
        if is_folder:
            for cid, cname, sub in list_folder(session, fid):
                if sub or not SAFE_NAME.match(cname):
                    raise ValueError(f"unexpected entry {name}/{cname!r}")
                out.append((cid, Path(name) / cname))
        else:
            out.append((fid, Path(name)))
    return out


def fetch(session: requests.Session, fid: str, target: Path) -> str:
    if target.exists() and target.stat().st_size > 0:
        return "skip"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    for attempt in range(4):
        try:
            with session.get(FILE_URL.format(id=fid), stream=True, timeout=120) as r:
                r.raise_for_status()
                if "text/html" in r.headers.get("Content-Type", ""):
                    raise RuntimeError("Drive returned an HTML page instead of the file")
                with tmp.open("wb") as fh:
                    for chunk in r.iter_content(1 << 16):
                        fh.write(chunk)
            tmp.replace(target)
            return "ok"
        except (requests.RequestException, RuntimeError) as e:
            if attempt == 3:
                return f"FAIL {e}"
            time.sleep(2 * (attempt + 1))
    return "FAIL"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", type=Path, default=Path("data/flic"))
    ap.add_argument("--from-local", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()

    session = requests.Session()
    files = plan(session)
    print(f"{len(files)} files listed on Drive")

    if a.from_local and a.from_local.is_dir():
        copied = 0
        for _, rel in files:
            src, dst = a.from_local / rel, a.dest / rel
            if src.is_file() and src.stat().st_size > 0 and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                copied += 1
        print(f"copied {copied} files from {a.from_local}")

    with ThreadPoolExecutor(a.workers) as pool:
        results = list(pool.map(lambda fr: (fr[1], fetch(session, fr[0], a.dest / fr[1])), files))
    fails = [(rel, s) for rel, s in results if s.startswith("FAIL")]
    print(f"downloaded {sum(s == 'ok' for _, s in results)}, skipped {sum(s == 'skip' for _, s in results)}, failed {len(fails)}")
    for rel, s in fails:
        print(f"  {rel}: {s}", file=sys.stderr)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
