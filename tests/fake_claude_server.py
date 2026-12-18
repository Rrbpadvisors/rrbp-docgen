"""Runs the web app with a stand-in for Claude, for tests/e2e_v2.py. Nothing is sent to Anthropic."""
import json, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from docgen import ai_client
STATE = {}
def fake(body, headers):
    c = body["messages"][0]["content"]
    text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if b.get("type") == "text")
    if "APPROVED TEMPLATES" in text:
        import re
        tid = None
        for m in re.finditer(r'"id": (\d+),\s*"title": "([^"]+)"', text):
            if m.group(2).startswith("CTC - Opening"):
                tid = int(m.group(1))
        ans = {"template_id": tid, "title": "Board resolution - current account with HDFC Bank",
               "values": {"custom.bank_name": "HDFC Bank Limited", "custom.bank_branch": "GIFT City Branch",
                          "custom.operating_instructions": "any two Directors jointly", "meeting.number": "5th",
                          "meeting.date": "2026-12-20", "meeting.time": "11:00 A.M.",
                          "meeting.venue": "the registered office of the Company"},
               "signatory_name": "Arjun Mehta", "missing": [], "notes": ["Confirm the branch name with the bank."]}
    elif "Requested change" in text and "made from a template" in text:
        ans = {"values": {"custom.operating_instructions": "any one Director singly"}, "needs_wording_change": False,
               "note": "operating instructions changed to any one Director singly"}
    elif "checking a draft" in text:
        ans = [{"severity": "warning", "message": "The signatory's address is not filled; the certified copy usually shows it.",
                "found": "", "expected": "address of Arjun Mehta", "source": "MCA master data"}]
    else:
        ans = {"document_type": "Other", "people": []}
    return {"content": [{"type": "text", "text": json.dumps(ans)}], "usage": {"input_tokens": 2400, "output_tokens": 350}}
ai_client.TRANSPORT = fake
import uvicorn
from web.app import app
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
