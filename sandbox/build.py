"""Build the browser test copy into build/sandbox/ - the folder published as the claude.ai test page.

    python sandbox/fetch_runtime.py     # once: downloads Python-for-browsers etc. into .sandbox-cache/
    python sandbox/build.py             # every change: copies the CURRENT app code into build/sandbox/

The screens (web/static/) and all Python code (docgen/, web/) are the server's own files, unchanged.
"""
import json
import re
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".sandbox-cache"
OUT = ROOT / "build" / "sandbox"
CORE = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
PACKAGES = ["lxml", "sqlite3", "jinja2", "markupsafe", "pydantic", "pydantic-core", "typing-extensions",
            "annotated-types", "anyio", "sniffio", "idna", "six", "pillow", "ssl", "hashlib"]
SKIP = ("__pycache__", ".pyc")


def app_zip(dest: Path):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for pkg, skip_dirs in (("docgen", {"ui"}), ("web", {"static"})):
            for f in sorted((ROOT / pkg).rglob("*")):
                rel = f.relative_to(ROOT)
                if f.is_file() and not any(s in str(rel) for s in SKIP) and not (set(rel.parts[1:-1]) & skip_dirs) \
                        and not (len(rel.parts) > 2 and rel.parts[1] in skip_dirs):
                    z.write(f, rel.as_posix())
        for f in sorted((ROOT / "sandbox" / "stubs").rglob("*.py")):
            z.write(f, f.relative_to(ROOT / "sandbox" / "stubs").as_posix())
        for f in (ROOT / "assets").glob("*.png"):          # bundled logo, if present
            z.write(f, f"assets/{f.name}")


def main():
    if not (CACHE / "pyodide" / "pyodide-lock.json").exists():
        raise SystemExit("Run python sandbox/fetch_runtime.py first.")
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "py").mkdir(parents=True)
    (OUT / "static").mkdir()

    # Python for browsers + packages
    lock = json.loads((CACHE / "pyodide" / "pyodide-lock.json").read_text())["packages"]
    by_norm = {k.lower().replace("_", "-"): v for k, v in lock.items()}
    for name in CORE + [by_norm[p]["file_name"] for p in PACKAGES] + [by_norm["openssl"]["file_name"]]:
        shutil.copy2(CACHE / "pyodide" / name, OUT / "py" / name)
    wheels = sorted(w.name for w in (CACHE / "wheels").glob("*.whl"))
    for w in wheels:
        shutil.copy2(CACHE / "wheels" / w, OUT / "py" / w)

    # the app's screens and code, exactly as the server serves them
    for f in ("app.js", "styles.css", "alpine.min.js", "icon.png"):
        shutil.copy2(ROOT / "web" / "static" / f, OUT / "static" / f)
    shutil.copy2(ROOT / "sandbox" / "sandbox.js", OUT / "static" / "sandbox.js")
    shutil.copy2(ROOT / "sandbox" / "sandbox.css", OUT / "static" / "sandbox.css")
    shutil.copy2(CACHE / "js" / "jszip" / "package" / "dist" / "jszip.min.js", OUT / "static" / "jszip.min.js")
    shutil.copy2(CACHE / "js" / "docx-preview" / "package" / "dist" / "docx-preview.min.js",
                 OUT / "static" / "docx-preview.min.js")
    app_zip(OUT / "app.zip")

    html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace('"/static/', '"static/')
    html = html.replace("<title>RRBP DocGen</title>", "<title>RRBP DocGen test copy</title>\n"
                        '<meta name="claude:search" content="A working test copy of RRBP DocGen, a compliance document '
                        "generator, running in the browser with sample data. Sign in, pick a template and a client, "
                        'fill the gaps and generate Word documents; manage templates, clients and settings.">')
    import hashlib, os, subprocess
    build_id = (os.environ.get("GITHUB_SHA") or subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                capture_output=True, text=True).stdout.strip() or hashlib.sha1((OUT / "app.zip").read_bytes()).hexdigest())[:7]
    manifest = {"packages": PACKAGES, "wheels": wheels, "build": build_id}
    loader = ('<link rel="stylesheet" href="static/sandbox.css">\n'
              f"<script>window.SANDBOX_MANIFEST = {json.dumps(manifest)};</script>\n"
              '<script src="py/pyodide.js"></script>\n<script src="static/jszip.min.js"></script>\n'
              '<script src="static/docx-preview.min.js"></script>\n<script src="static/sandbox.js"></script>\n')
    html = html.replace('<script defer src="static/app.js"></script>', loader + '<script defer src="static/app.js"></script>')
    overlay = ('<div id="sb-loading"><div class="sb-card"><div class="brand-mark">RRBP</div>'
               '<h1>RRBP DocGen test copy</h1><p class="sb-msg">Starting…</p><div class="sb-bar"><i></i></div>'
               '<p class="sb-note">Runs entirely in your browser with sample data. Nothing here touches the live '
               'site or real client data.</p></div></div>')
    html = re.sub(r'(<body[^>]*>)', r'\1\n' + overlay, html, count=1)
    (OUT / "index.html").write_text(html, encoding="utf-8")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"built {OUT} - {len(list(OUT.rglob('*')))} files, {size:.1f} MB")


if __name__ == "__main__":
    main()
