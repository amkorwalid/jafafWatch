"""Render the HBase shell transcripts in docs/screenshots/hbase/ (H01.txt ...) as
terminal images (H01.png ...). The text is shown exactly as captured. A scan with
more than 35 rows keeps its first and last 15 rows and says how many are not shown;
the .txt file next to the image holds the full output.

Needs the containers running with the real data loaded, plus two packages that are
not in requirements.txt (they are only for taking screenshots):
  pip install docker playwright
Playwright drives the installed Microsoft Edge (channel "msedge"); no browser download.

Usage (from the repository root):
  python scripts/screenshots/render_hbase.py
"""
import html
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
TX = OUT = ROOT / "docs" / "screenshots" / "hbase"
KEEP = 15  # rows kept at each end of a long scan

PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body {{ margin: 0; padding: 16px; background: #ffffff; }}
.win {{ display: inline-block; border-radius: 8px; overflow: hidden; border: 1px solid #3c3c3c;
        box-shadow: 0 2px 10px rgba(0,0,0,.25); min-width: 900px; }}
.bar {{ background: #2d2d2d; color: #cccccc; font: 13px Segoe UI, sans-serif; padding: 7px 12px; }}
.bar span {{ display: inline-block; width: 11px; height: 11px; border-radius: 50%; margin-right: 6px; background: #5a5a5a; }}
pre {{ margin: 0; padding: 12px 16px; background: #0c0c0c; color: #cccccc;
       font: 14px/1.35 Consolas, 'Cascadia Mono', monospace; }}
.cut {{ color: #e5c07b; font-style: italic; }}
</style></head><body><div class="win"><div class="bar"><span></span><span></span><span></span>
&nbsp;docker compose exec hbase hbase shell</div><pre>{body}</pre></div></body></html>"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 1500, "height": 800}, device_scale_factor=1.5)
    for f in sorted(p for p in TX.glob("H*.txt") if p.name[:1] == "H"):
        lines = f.read_text(encoding="utf-8").rstrip("\n").split("\n")
        rows = [i for i, l in enumerate(lines) if re.match(r"^ [A-Z]{3}#\d{4}-\d{2}-\d{2} ", l)]
        parts = [html.escape(l.rstrip()) for l in lines]
        if len(rows) > 2 * KEEP + 5:
            first, last = rows[KEEP], rows[-KEEP]
            n = last - first
            parts = parts[:first] + [f'<span class="cut">[ ... {n} rows not shown in this image; full output in {f.name} ... ]</span>'] + parts[last:]
        page.set_content(PAGE.format(body="\n".join(parts)))
        page.locator(".win").screenshot(path=str(OUT / f"{f.stem}.png"))
        print(f.stem, len(lines), "lines", flush=True)
    browser.close()
