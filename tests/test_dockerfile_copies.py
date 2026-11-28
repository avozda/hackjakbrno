"""Every app.* module the api image imports must be COPY'd by the root Dockerfile.

Some imports are lazy (inside functions), so a missing file would only fail at request time
in production, e.g. `No module named 'app.llm'` on the first after photo.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPORT = re.compile(r"^\s*(?:from|import)\s+(app(?:\.\w+)+)", re.M)
FROM_APP = re.compile(r"^\s*from\s+app\s+import\s+([\w, ]+)", re.M)


def _copied_paths() -> set[Path]:
    paths: set[Path] = set()
    for line in (ROOT / "Dockerfile").read_text().splitlines():
        parts = line.split()
        if not parts or parts[0] != "COPY":
            continue
        for src in parts[1:-1]:
            for p in ROOT.glob(src):
                paths.update(p.rglob("*.py") if p.is_dir() else [p])
    return {p.relative_to(ROOT) for p in paths if p.suffix == ".py"}


def _module_file(module: str) -> list[Path]:
    rel = Path(*module.split("."))
    return [rel.with_suffix(".py"), rel / "__init__.py"]


def test_imported_app_modules_are_in_the_image():
    copied = _copied_paths()
    missing = set()
    for path in copied:
        text = (ROOT / path).read_text(encoding="utf-8")  # sources are UTF-8; Windows defaults to cp1250
        modules = set(IMPORT.findall(text))
        for names in FROM_APP.findall(text):
            modules.update(f"app.{n.strip()}" for n in names.split(",") if n.strip())
        for module in modules:
            candidates = _module_file(module)
            if not any((ROOT / c).exists() for c in candidates):
                continue  # not a module file (e.g. a name imported from a package)
            if not any(c in copied for c in candidates):
                missing.add(f"{module} (imported by {path})")
    assert not missing, "Add to the Dockerfile COPY lines: " + ", ".join(sorted(missing))
