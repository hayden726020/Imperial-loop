from __future__ import annotations

import argparse
import json
import re
import sys

SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def check(actual: str, event: str, head: str, merge: str) -> tuple[bool, list[str]]:
    errors: list[str] = []
    values = {"actual": actual, "event": event, "head": head, "merge": merge}
    for name, value in values.items():
        if not SHA_RE.fullmatch(value or ""):
            errors.append(f"{name} must be a non-empty 40-char lowercase SHA")
    if not errors:
        if actual != event:
            errors.append("actual checkout must equal event_sha")
        if merge != actual:
            errors.append("pr_merge_commit_sha must equal actual checkout")
        if actual == head:
            errors.append("actual checkout must not equal pr_head_sha")
    return (not errors, errors)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--actual", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--merge", required=True)
    args = parser.parse_args()
    ok, errors = check(args.actual.strip(), args.event.strip(), args.head.strip(), args.merge.strip())
    print(json.dumps({
        "status": "checkout-contract-ok" if ok else "checkout-contract-failed",
        "actual": args.actual.strip(),
        "event": args.event.strip(),
        "head": args.head.strip(),
        "merge": args.merge.strip(),
        "errors": errors,
    }, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())