"""Run couchbase/queries.sqlpp in the Couchbase Query Workbench (headless Edge) and
screenshot each result: docs/screenshots/couchbase/C01.png ... C12.png, with the
query service response next to each (C01.json ...). Scan consistency is set to
request_plus in the Workbench preferences, so each query sees the writes before it.
The queries run in order, C1 to C12, so the test documents are removed at the end.

Needs the containers running with the real data loaded, plus two packages that are
not in requirements.txt (they are only for taking screenshots):
  pip install docker playwright
Playwright drives the installed Microsoft Edge (channel "msedge"); no browser download.

Usage (from the repository root):
  python scripts/screenshots/capture_couchbase.py
"""
import re
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "screenshots" / "couchbase"
OUT.mkdir(parents=True, exist_ok=True)
URL = "http://localhost:8091/ui/index.html"

text = (ROOT / "couchbase" / "queries.sqlpp").read_text(encoding="utf-8")
blocks = []
for m in re.finditer(r"/\* (C\d+) - .*?\*/\n(.*?;)", text, re.S):
    label = m.group(0).split("\n", 1)[0]
    blocks.append((m.group(1), label + "\n" + m.group(2).strip()))
assert len(blocks) == 12, len(blocks)

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    pg = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1.5)
    pg.goto(URL)
    pg.wait_for_selector("#auth-username-input")
    pg.fill("#auth-username-input", "Administrator")
    pg.fill("#auth-password-input", "password")
    pg.click("button:has-text('Sign In')")
    pg.wait_for_timeout(5000)
    pg.goto(URL + "#/query/workbench")
    pg.wait_for_selector(".ace_editor")
    pg.wait_for_timeout(3000)

    # Run-time preferences: scan consistency request_plus, so each read sees the writes before it
    pg.click(".icon.fa-cog")
    pg.wait_for_timeout(1000)
    pg.locator("select[name=scan_consistency]").first.select_option("request_plus")
    pg.click("button:has-text('Save Preferences')")
    pg.wait_for_timeout(1000)

    for qid, query in blocks:
        pg.evaluate("""q => {
            const el = document.querySelectorAll('.ace_editor')[0];
            const e = ace.edit(el);
            e.setValue(q, 1);
            let st = document.getElementById('shot-style');
            if (!st) { st = document.createElement('style'); st.id = 'shot-style'; document.head.appendChild(st); }
            const h = (e.session.getLength() + 1) * e.renderer.lineHeight + 8;
            st.textContent = `.wb-ace-editor.ace_editor { height: ${h}px !important; }`;
        }""", query)
        with pg.expect_response(lambda r: "query/service" in r.url and r.request.method == "POST", timeout=60000) as resp:
            pg.click("button:has-text('Execute')")
        body = resp.value.json()
        pg.wait_for_timeout(1500)
        view = "Table" if query.split("\n", 1)[1].lstrip().upper().startswith("SELECT") else "JSON"
        pg.locator(f"text='{view}'").first.click()
        pg.wait_for_timeout(1000)
        pg.evaluate("""() => { const e = ace.edit(document.querySelectorAll('.ace_editor')[0]);
            const n = e.session.getLength() + 1;
            e.setOptions({maxLines: n, minLines: n}); e.resize(true);
            }""")
        pg.wait_for_timeout(600)
        name = f"C{int(qid[1:]):02d}"
        pg.screenshot(path=str(OUT / f"{name}.png"))
        summary = {"status": body.get("status"), "metrics": body.get("metrics"), "errors": body.get("errors"),
                   "results": body.get("results")}
        (OUT / f"{name}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
        print(qid, body.get("status"), body.get("metrics", {}).get("resultCount"), body.get("metrics", {}).get("mutationCount"), flush=True)
    browser.close()
