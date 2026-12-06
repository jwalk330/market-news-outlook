"""Preview the phone app locally with dry-run data (no API calls).

    python -m pipeline.run --dry-run --topic "AI chips"
    python scripts/preview.py          # then open http://localhost:8000

Copies docs/ plus dryrun_output/docs/data into dryrun_output/site and serves it.
"""
import functools
import os
import http.server
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "dryrun_output" / "site"
DATA = ROOT / "dryrun_output" / "docs" / "data"

if not DATA.exists():
    sys.exit('Run a dry run first: python -m pipeline.run --dry-run --topic "AI chips"')
if SITE.exists():
    shutil.rmtree(SITE)
shutil.copytree(ROOT / "docs", SITE, ignore=shutil.ignore_patterns("data"))
shutil.copytree(DATA, SITE / "data")

port = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8000))
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
print(f"Serving {SITE} at http://localhost:{port}")
http.server.ThreadingHTTPServer(("127.0.0.1", port), handler).serve_forever()
