"""Download what the browser test copy needs into .sandbox-cache/ (not committed to git, ~25 MB).

    python sandbox/fetch_runtime.py

- Pyodide 0.27.7 (Python compiled for browsers) and its built packages: lxml, sqlite3, pydantic, pillow, ...
  from the official GitHub release
- pure-Python wheels the app needs (python-docx, docxtpl, docxcompose, fastapi, starlette, python-multipart)
  from PyPI
- docx-preview + jszip (shows Word files in the page) from npm
"""
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".sandbox-cache"
PYODIDE_VERSION = "0.27.7"
PYODIDE_URL = f"https://github.com/pyodide/pyodide/releases/download/{PYODIDE_VERSION}/pyodide-{PYODIDE_VERSION}.tar.bz2"
CORE = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
PACKAGES = ["lxml", "sqlite3", "jinja2", "markupsafe", "pydantic", "pydantic-core", "typing-extensions",
            "annotated-types", "anyio", "sniffio", "idna", "six", "pillow", "ssl", "hashlib", "openssl"]
PURE = ["python-docx==1.2.0", "docxtpl==0.20.2", "docxcompose==2.2.0", "fastapi==0.115.12",
        "starlette==0.46.2", "python-multipart==0.0.20", "pypdf==6.17.0"]
NPM = ["docx-preview@0.3.5", "jszip@3.10.1"]


def norm(n):
    return n.lower().replace("_", "-")


def main():
    py_dir, wheel_dir, js_dir = CACHE / "pyodide", CACHE / "wheels", CACHE / "js"
    for d in (py_dir, wheel_dir, js_dir):
        d.mkdir(parents=True, exist_ok=True)
    tar_path = CACHE / f"pyodide-{PYODIDE_VERSION}.tar.bz2"
    if not (py_dir / "pyodide-lock.json").exists():
        if not tar_path.exists():
            print("downloading", PYODIDE_URL, "(~390 MB, once)")
            urllib.request.urlretrieve(PYODIDE_URL, tar_path)
        with tarfile.open(tar_path) as tar:
            lock_member = next(m for m in tar if m.name.endswith("/pyodide-lock.json"))
            lock = json.load(tar.extractfile(lock_member))["packages"]
            by_norm = {norm(k): v for k, v in lock.items()}
            wanted = set(CORE) | {by_norm[norm(p)]["file_name"] for p in PACKAGES}
            tar.extractall(py_dir, members=[m for m in tar.getmembers() if Path(m.name).name in wanted],
                           filter=lambda m, path: m.replace(name=Path(m.name).name))
        print("pyodide files:", len(list(py_dir.iterdir())))
    have = {norm(w.name.split("-")[0]) for w in wheel_dir.glob("*.whl")}
    missing = [p for p in PURE if norm(p.split("==")[0]) not in have]
    if missing:
        subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "-d",
                        str(wheel_dir), "-q", *missing], check=True)
    for spec in NPM:
        name = spec.split("@")[0]
        if not (js_dir / name).exists():
            subprocess.run(["npm", "pack", spec, "--silent"], cwd=js_dir, check=True)
            tgz = next(js_dir.glob(f"{name}-*.tgz"))
            with tarfile.open(tgz) as t:
                t.extractall(js_dir / name, filter="data")
            tgz.unlink()
    print("runtime ready in", CACHE)


if __name__ == "__main__":
    shutil.which("npm") or sys.exit("npm is needed")
    main()
