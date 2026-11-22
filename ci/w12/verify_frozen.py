from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path.cwd()
HASH_FILE = Path(__file__).resolve().parent / "frozen-37.lf.sha256"


def main() -> int:
    entries = []
    for line in HASH_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("  ", 1)
        if len(parts) != 2:
            raise SystemExit(f"bad hash line: {line!r}")
        entries.append((parts[0].lower(), parts[1]))
    if len(entries) != 37:
        raise SystemExit(f"expected 37 frozen files, got {len(entries)}")
    missing = []
    mismatched = []
    for expected, relative in entries:
        path = ROOT / relative
        if not path.exists():
            missing.append(relative)
            continue
        normalized = path.read_bytes().replace(b"\r\n", b"\n")
        actual = hashlib.sha256(normalized).hexdigest()
        if actual != expected:
            mismatched.append(relative)
    if missing or mismatched:
        print(json.dumps({"status": "failed", "missing": missing, "mismatched": mismatched}, ensure_ascii=False))
        return 1
    print(json.dumps({
        "status": "frozen-ok",
        "files": len(entries),
        "normalization": "CRLF->LF",
        "hash": "SHA-256",
        "workflow_present": (ROOT / ".github/workflows/w12-full-regression.yml").exists(),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())