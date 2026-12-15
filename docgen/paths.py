"""File-system locations used by the app.

Data lives in %APPDATA%\\RRBP DocGen on Windows (~/.rrbp_docgen elsewhere).
Generated documents default to Documents\\RRBP DocGen\\Clients.
"""
import os
import sys
from pathlib import Path


def _base_dir() -> Path:
    """Folder that holds bundled assets (works inside a PyInstaller build too)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
ASSETS_DIR = BASE_DIR / "assets"


def data_dir() -> Path:
    override = os.environ.get("RRBP_DOCGEN_HOME")
    if override:
        d = Path(override)
    elif os.name == "nt":
        d = Path(os.environ.get("APPDATA", Path.home())) / "RRBP DocGen"
    else:
        d = Path.home() / ".rrbp_docgen"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sub(name: str) -> Path:
    d = data_dir() / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "docgen.sqlite3"


def default_output_dir() -> Path:
    docs = Path.home() / "Documents"
    d = (docs if docs.exists() else Path.home()) / "RRBP DocGen" / "Clients"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _valid_image(p: Path) -> bool:
    try:
        from PIL import Image
        with Image.open(p) as im:
            im.load()
        return True
    except ImportError:
        return p.stat().st_size > 100
    except Exception:
        return False


def logo_path() -> Path | None:
    """Custom logo set in Settings wins, then the bundled asset. Broken files are ignored."""
    for cand in (data_dir() / "branding" / "logo.png", ASSETS_DIR / "rrbp_logo.png"):
        if cand.exists() and _valid_image(cand):
            return cand
    return None
