"""
Download the two third-party front-end files PetTrack serves locally. Run once after unzipping:

    python scripts/fetch_vendor.py

  * static/vendor/htmx.min.js     htmx 2.0.4 (BSD 0-Clause) - enables HTMX navigation
  * static/fonts/Dokdo-Regular.ttf Dokdo (SIL Open Font License) - login page tagline

After this the app needs no internet access. Without these files PetTrack still works:
pages use normal full-page navigation and the tagline falls back to a cursive font.

If you have run `npm install`, htmx is copied from node_modules (verified by npm's lockfile)
instead of being downloaded.
"""
import argparse
import base64
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTMX_VERSION = "2.0.4"
HTMX_URL = f"https://cdn.jsdelivr.net/npm/htmx.org@{HTMX_VERSION}/dist/htmx.min.js"
# Subresource-integrity hash published in the htmx 2.0.4 installation docs.
HTMX_SHA384 = "HGfztofotfshcF7+8n44JQL2oJmowVChPTg48S+jvZoztPfvwD79OC/LTtG6dMp+"
DOKDO_URL = "https://github.com/google/fonts/raw/main/ofl/dokdo/Dokdo-Regular.ttf"


def sha384(data):
    return base64.b64encode(hashlib.sha384(data).digest()).decode()


def download(url):
    with urllib.request.urlopen(url, timeout=30) as resp:   # noqa: S310 (fixed https URLs)
        return resp.read()


def fetch_htmx(trust):
    target = ROOT / "static" / "vendor" / "htmx.min.js"
    local = ROOT / "node_modules" / "htmx.org" / "dist" / "htmx.min.js"
    if local.exists():
        shutil.copyfile(local, target)
        print(f"htmx: copied from {local.relative_to(ROOT)}")
        return True
    data = download(HTMX_URL)
    digest = sha384(data)
    if digest != HTMX_SHA384 and not trust:
        print("htmx: the downloaded file does not match the expected hash - NOT saved.")
        print(f"      expected sha384-{HTMX_SHA384}\n      received sha384-{digest}")
        print("      Compare with https://htmx.org/docs/#installing, or use `npm install` and run this again.")
        return False
    target.write_bytes(data)
    print(f"htmx: saved {target.relative_to(ROOT)} ({len(data):,} bytes, sha384-{digest})")
    return True


def fetch_dokdo():
    target = ROOT / "static" / "fonts" / "Dokdo-Regular.ttf"
    data = download(DOKDO_URL)
    if data[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
        print("Dokdo: the download is not a font file - NOT saved.")
        return False
    target.write_bytes(data)
    print(f"Dokdo: saved {target.relative_to(ROOT)} ({len(data):,} bytes)")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trust-download", action="store_true",
                    help="save htmx even if its hash differs (only after checking the hash yourself)")
    args = ap.parse_args()
    ok = True
    for name, fn in (("htmx", lambda: fetch_htmx(args.trust_download)), ("Dokdo", fetch_dokdo)):
        try:
            ok = fn() and ok
        except OSError as exc:
            print(f"{name}: download failed ({exc}). Check your internet connection and try again.")
            ok = False
    print("Done. Restart PetTrack to use HTMX navigation." if ok else "Some files were not downloaded (see above).")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
