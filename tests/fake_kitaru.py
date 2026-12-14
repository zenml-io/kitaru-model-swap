#!/usr/bin/env python3
"""Stand-in Kitaru CLI for the offline report test.

Reads trimmed fixtures from KITARU_FIXTURE_DIR and prints the JSON envelope
the real CLI uses. Lists are paged with --size and --cursor.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def fail(message: str) -> None:
    print(json.dumps({"ok": False, "error": {"kind": "fixture", "message": message}}))
    raise SystemExit(1)


def flag(args: list[str], name: str) -> str | None:
    if name not in args:
        return None
    index = args.index(name)
    if index + 1 >= len(args):
        fail(f"missing value for {name}")
    return args[index + 1]


def page(items: list[dict], size: int, cursor: str | None) -> None:
    start = int(cursor) if cursor else 0
    chunk = items[start : start + size]
    nxt = start + size
    truncated = nxt < len(items)
    print(
        json.dumps(
            {
                "ok": True,
                "items": chunk,
                "page": {
                    "limit": size,
                    "next_cursor": str(nxt) if truncated else None,
                    "truncated": truncated,
                },
            }
        )
    )


def main() -> None:
    if os.environ.get("KITARU_ACTIVE_SKILL") != "kitaru-model-swap":
        fail("KITARU_ACTIVE_SKILL must be kitaru-model-swap")
    fixture_dir = os.environ.get("KITARU_FIXTURE_DIR")
    if not fixture_dir:
        fail("KITARU_FIXTURE_DIR is not set")
    root = Path(fixture_dir)
    args = sys.argv[1:]
    if args[:2] == ["--output", "json"]:
        args = args[2:]
    if len(args) < 2:
        fail(f"unexpected command: {args}")

    if args[:2] in (["replay", "list"], ["evaluation", "list"]):
        filt = json.loads(flag(args, "--filter") or "{}")
        run_id = filt.get("value")
        name = "replays.json" if args[0] == "replay" else "evaluations.json"
        payload = json.loads((root / name).read_text(encoding="utf-8"))
        items = payload.get(run_id) or []
        size = int(flag(args, "--size") or "20")
        page(items, size, flag(args, "--cursor"))
        return

    if args[:2] == ["session", "get"] and len(args) >= 3:
        sessions = json.loads((root / "sessions.json").read_text(encoding="utf-8"))
        item = sessions.get(args[2])
        if item is None:
            fail(f"no fixture for session {args[2]}")
        print(json.dumps({"ok": True, "item": item}))
        return

    fail(f"unexpected command: {args}")


if __name__ == "__main__":
    main()
