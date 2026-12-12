"""Short id that changes whenever a file in static/ changes. It goes on script and style addresses (so browsers and a CDN can keep them for a year)
and tells open apps that a new version is ready."""
import hashlib
from pathlib import Path

STATIC = Path(__file__).parent / "static"
_build = {"stamp": None, "id": "0"}


def build_id():
    files = sorted(p for p in STATIC.iterdir() if p.suffix in (".js", ".css", ".html", ".webmanifest"))
    stamp = tuple((p.name, p.stat().st_mtime_ns) for p in files)
    if stamp != _build["stamp"]:
        _build["stamp"], _build["id"] = stamp, hashlib.md5(repr(stamp).encode()).hexdigest()[:8]
    return _build["id"]


