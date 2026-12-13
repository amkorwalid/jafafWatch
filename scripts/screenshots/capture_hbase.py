"""Run hbase/queries.hbase in one interactive HBase shell session, through a real
terminal (TTY) opened with the Docker API, and save the transcript of each query
block (prompt, command and output, as printed) to docs/screenshots/hbase/H01.txt ... H10.txt.
Then run render_hbase.py to turn them into images.

Needs the containers running with the real data loaded, plus two packages that are
not in requirements.txt (they are only for taking screenshots):
  pip install docker playwright
Playwright drives the installed Microsoft Edge (channel "msedge"); no browser download.

Usage (from the repository root):
  python scripts/screenshots/capture_hbase.py
"""
import re
import time
from pathlib import Path

import docker

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "screenshots" / "hbase"
OUT.mkdir(parents=True, exist_ok=True)

PROMPT = re.compile(rb"hbase\(main\):\d+:\d+[>*] $")
ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

# query blocks: "# Hn - ..." comment line followed by the statements
blocks, cur = [], None
for line in (ROOT / "hbase" / "queries.hbase").read_text(encoding="utf-8").splitlines():
    m = re.match(r"# (H\d+) - ", line)
    if m:
        cur = {"id": m.group(1), "lines": []}
        blocks.append(cur)
    elif cur and line.strip() and not line.startswith("# ---"):
        cur["lines"].append(line)

client = docker.from_env()
cont = client.containers.get("agri-hbase")
ex = client.api.exec_create(cont.id, "hbase shell", stdin=True, tty=True,
                            environment={"TERM": "dumb", "COLUMNS": "150", "LINES": "60"})
sock = client.api.exec_start(ex["Id"], socket=True, tty=True)
raw = getattr(sock, "_sock", sock)


def read_until_prompt(timeout=180):
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        try:
            chunk = raw.recv(65536)
        except Exception:
            chunk = b""
        if chunk:
            buf += chunk
            if PROMPT.search(ANSI.sub(b"", buf).replace(b"\r", b"")):
                return buf
        else:
            time.sleep(0.05)
    raise TimeoutError(buf[-500:])


def clean(b: bytes) -> str:
    return ANSI.sub(b"", b).replace(b"\r\n", b"\n").replace(b"\r", b"").decode("utf-8", "replace")


banner = read_until_prompt()
prompt = PROMPT.search(ANSI.sub(b"", banner).replace(b"\r", b"")).group().decode()

for b in blocks:
    text = prompt
    for line in b["lines"]:
        raw.send(line.encode() + b"\n")
        out = clean(read_until_prompt())
        text += out
        prompt = ""  # the next prompt is already at the end of `out`
    # keep the trailing prompt for the next block's first line, drop it here
    m = re.search(r"hbase\(main\):\d+:\d+[>*] $", text)
    prompt = m.group()
    text = text[: m.start()].rstrip("\n") + "\n"
    (OUT / f"{b['id'][0]}{int(b['id'][1:]):02d}.txt").write_text(text, encoding="utf-8")
    print(b["id"], len(text.splitlines()), "lines", flush=True)

raw.send(b"exit\n")
