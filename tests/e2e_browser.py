"""Browser smoke test: runs the real app in Chromium and saves screenshots.
Needs:  pip install playwright && playwright install chromium
Run:    python tests/e2e_browser.py [screenshot-folder]
Starts its own server (TEST environment, throw-away data) on port 8799, then:
first-time setup -> dashboard -> generate a document -> library -> studio -> entity master -> settings.
Prints OK, or the browser errors it saw."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "screenshots")
OUT.mkdir(parents=True, exist_ok=True)
HOME = tempfile.mkdtemp(prefix="docgen_e2e_")
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"


def main():
    env = dict(os.environ, RRBP_DOCGEN_HOME=HOME, DOCGEN_ENV="test", GIT_SHA=os.environ.get("GIT_SHA", "local"))
    srv = subprocess.Popen([sys.executable, "-m", "web", "--host", "127.0.0.1", "--port", str(PORT)], cwd=ROOT,
                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + "/api/health", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        from playwright.sync_api import sync_playwright
        errors = []
        code = (Path(HOME) / "setup_code.txt").read_text().strip()
        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("dialog", lambda d: d.accept())

            def shot(name):
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / f"{name}.png"))

            page.goto(BASE)
            page.wait_for_selector("text=First-time setup")
            page.fill("input[placeholder='XXXX-XXXX-XXXX']", code)
            page.fill("input[placeholder='Bharat Prajapat']", "Test Partner")
            page.fill("input[autocomplete=username]", "tester")
            pw = page.locator("input[type=password]")
            pw.nth(0).fill("Tester2026pass")
            pw.nth(1).fill("Tester2026pass")
            page.click("button:has-text('Create account')")
            page.wait_for_selector("text=Documents generated")
            shot("01_dashboard")
            page.click(".nav a:has-text('Generate')")
            page.wait_for_selector(".item:has-text('Opening of Bank Account')")
            page.click(".item:has-text('Opening of Bank Account')")
            page.wait_for_selector("#f_custom\\.bank_name")
            page.fill("#f_custom\\.bank_name", "HDFC Bank Limited")
            page.fill("#f_custom\\.bank_branch", "GIFT City")
            page.fill("#f_custom\\.operating_instructions", "any one of the Directors singly")
            page.wait_for_timeout(1200)
            page.click("button.big:has-text('Generate')")
            page.wait_for_selector(".results .res", timeout=120000)
            shot("02_generate")
            page.click(".nav a:has-text('Template Library')")
            page.wait_for_selector("tr.click")
            page.click("tr.click >> nth=0")
            page.wait_for_selector("text=Variables used")
            shot("03_library")
            page.click(".nav a:has-text('Template Studio')")
            page.click("button:has-text('Try the included sample')")
            page.wait_for_selector("text=Proposed variables")
            shot("04_studio")
            page.click(".nav a:has-text('Entity Master')")
            page.wait_for_selector("text=Save details")
            shot("05_clients")
            page.click(".nav a:has-text('Settings')")
            page.wait_for_selector("text=Branding and letterheads")
            shot("06_settings")
            b.close()
        errors = [e for e in errors if "favicon" not in e]
        if errors:
            print("BROWSER ERRORS:\n" + "\n".join(errors[:20]))
            return 1
        print(f"OK - browser test passed, screenshots in {OUT}")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    sys.exit(main())
