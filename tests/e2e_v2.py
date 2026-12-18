"""Browser test of the v2 workflow (server version, Claude replaced by tests/fake_claude_server.py).
Run: python tests/e2e_v2.py [screenshot-folder]   - prints ERRORS: none when everything worked."""
import os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "screenshots" / "v2"); OUT.mkdir(parents=True, exist_ok=True)
HOME = tempfile.mkdtemp(prefix="docgen_v2e2e_"); PORT = 8798; BASE = f"http://127.0.0.1:{PORT}"
MCA = str(ROOT / "tests" / "data" / "mca_master_sample.pdf")
env = dict(os.environ, RRBP_DOCGEN_HOME=HOME, DOCGEN_ENV="test", GIT_SHA="v2test")
srv = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_claude_server.py"), str(PORT)], env=env)
try:
    for _ in range(60):
        try: urllib.request.urlopen(BASE + "/api/health", timeout=2); break
        except Exception: time.sleep(0.5)
    from playwright.sync_api import sync_playwright
    errors = []
    code = (Path(HOME) / "setup_code.txt").read_text().strip()
    with sync_playwright() as p:
        b = p.chromium.launch(); page = b.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        def resp(r):
            if r.status >= 400:
                try: errors.append(f"{r.status} {r.request.method} {r.url} {r.text()[:200]}")
                except Exception: errors.append(f"{r.status} {r.url}")
        page.on("response", resp)
        def shot(n, full=False): page.wait_for_timeout(700); page.screenshot(path=str(OUT / f"{n}.png"), full_page=full)
        page.goto(BASE); page.wait_for_selector("text=First-time setup")
        page.fill("input[placeholder='XXXX-XXXX-XXXX']", code); page.fill("input[placeholder='Bharat Prajapat']", "Test Partner")
        page.fill("input[autocomplete=username]", "partner"); pw = page.locator("input[type=password]")
        pw.nth(0).fill("Partner2026pass"); pw.nth(1).fill("Partner2026pass"); page.click("button:has-text('Create account')")
        page.wait_for_selector("text=Drafting assistant"); shot("01_dashboard")
        # settings: AI on
        page.click(".nav a:has-text('Settings')"); page.wait_for_selector("text=AI (Claude)")
        page.check("text=Switch on AI"); page.fill("input[placeholder^='sk-ant']", "sk-ant-test")
        page.click("button:has-text('Save settings')"); page.wait_for_timeout(1200); shot("02_settings", True)
        # MCA upload
        page.click(".nav a:has-text('Clients')"); page.wait_for_selector("text=Upload MCA master data")
        page.set_input_files(".page-head input[type=file]", MCA)
        page.wait_for_selector("text=New client from MCA"); shot("03_mca_review")
        page.click("button:has-text('Approve')"); page.wait_for_selector("h2:has-text('SUNRISE DEMO TRADING')"); shot("04_client")
        page.click(".tabs button:has-text('Records')"); page.wait_for_selector("text=MCA master data"); shot("05_records")
        # assistant
        page.click(".nav a:has-text('Assistant')"); page.wait_for_selector("text=What do you need?")
        page.fill(".assist textarea", "Board resolution for opening a current account with HDFC Bank, GIFT City branch for Sunrise Demo Trading. Meeting on 20 December 2026 at 11 am; any two directors to operate; Arjun Mehta signs.")
        shot("06_assistant")
        page.click("button:has-text('Prepare draft')"); page.wait_for_selector("text=Accuracy checks", timeout=20000); shot("07_draft", True)
        page.click("button:has-text('Ask AI to change')"); page.fill(".grid.draft textarea", "make it any one director singly")
        page.click("button:has-text('Apply change')"); page.wait_for_selector("text=revision 2", timeout=30000)
        page.click("button:has-text('Check with AI')"); page.wait_for_timeout(1500); shot("08_after_change", True)
        page.click(".tabs button:has-text('Fields')"); page.wait_for_timeout(400)
        page.fill("textarea[id='v_signatory.address']", "12, Demo Society, Ahmedabad 380009")
        page.fill("input[id='v_doc.place']", "Ahmedabad")
        page.click("button:has-text('Save & regenerate')"); page.wait_for_selector("text=revision 3", timeout=30000)
        page.click("button:has-text('Run checks')"); page.wait_for_timeout(1500); shot("08b_clean", True)
        page.click("button:has-text('Approve & finalise')")
        page.wait_for_timeout(500)
        if page.locator("div[role=dialog] button:has-text('Approve')").count():
            page.click("div[role=dialog] button:has-text('Approve')")
        page.wait_for_timeout(2500); shot("09_approved", True)
        page.click(".nav a:has-text('Drafts')"); page.wait_for_selector("text=Every draft is saved"); shot("10_drafts")
        page.click(".nav a:has-text('Settings')"); page.wait_for_selector("text=Masters"); page.locator("text=Masters: categories").scroll_into_view_if_needed(); shot("11_masters")
        b.close()
    print("ERRORS:", errors or "none")
finally:
    srv.terminate()
