"""The api image must carry the meal context: app/tray/leftovers.py loads app.vision.menu through
importlib, which tests/test_dockerfile_copies.py cannot see, and a missing copy fails silently
(the prompt falls back to the lines without kitchen context).

The test rebuilds the image's file tree from the Dockerfile COPY lines and runs the lookup there.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
import json
from app.tray import leftovers

recipes = [
    {"name": "*polévka celerová krémová N + D"},
    {"name": "*rizoto s masem,zeleninou a sýrem d.3,9,BLP"},
    {"name": "salát okurkový - N"},
    {"name": "jídlo, které v tabulce není"},
]
context = leftovers._meal_context(recipes)
print(json.dumps({
    "lines": context.lines if context else None,
    "rules": len(context.rules) if context else 0,
    "prompt": leftovers.build_prompt_v2(recipes, context),
}))
"""


def _image_tree(target: Path) -> None:
    """Copy what the Dockerfile COPY lines take, to the same relative places."""
    for line in (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts or parts[0] != "COPY":
            continue
        *sources, destination = parts[1:]
        for pattern in sources:
            for source in ROOT.glob(pattern):
                if source.is_dir():
                    shutil.copytree(source, target / destination, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns("__pycache__"))
                else:
                    place = target / destination
                    if destination.endswith("/") or len(sources) > 1:
                        place = place / source.name
                    place.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, place)


def test_meal_context_works_from_the_image_files(tmp_path: Path) -> None:
    import json

    _image_tree(tmp_path)
    assert not (tmp_path / "app" / "vision" / "pipeline.py").exists(), "the vision pipeline is not meant for the api image"
    done = subprocess.run([sys.executable, "-X", "utf8", "-c", SCRIPT], cwd=tmp_path, capture_output=True, text=True,
                          encoding="utf-8", env={"PYTHONPATH": str(tmp_path), "SYSTEMROOT": "C:\\Windows",
                                                 "PATH": str(Path(sys.executable).parent)}, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["lines"] is not None, "meal context not available from the image files"
    assert all(out["lines"][:3]), "the Saturday lunch recipes must be found in the kitchen table"
    assert out["lines"][3] is None, "an unknown recipe falls back to the kind line"
    assert out["rules"] > 0
    assert "risotto" in out["prompt"] and "kind:" in out["prompt"]
