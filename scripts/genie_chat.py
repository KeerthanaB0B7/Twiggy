"""Terminal chat with Genie (Step 5 acceptance harness).

Creates a fresh demo user via /api/auth/signup (or accepts --token), then runs a REPL
against POST /api/chat. Ctrl-D / 'quit' to exit.

Usage:
    .venv/Scripts/python scripts/genie_chat.py [base_url] [--token JWT] [--city X] [--diet veg] [--budget N]
"""
from __future__ import annotations

import argparse
import sys
import time
import uuid

import httpx2


def get_token(base: str, args) -> str:
    if args.token:
        return args.token
    email = f"genie-{uuid.uuid4().hex[:8]}@example.com"
    r = httpx2.post(
        f"{base}/api/auth/signup",
        json={
            "email": email,
            "password": "GenieDemo!23",
            "city": args.city,
            "diet": args.diet,
            "budget": args.budget,
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["token"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("base", nargs="?", default="http://127.0.0.1:8000")
    ap.add_argument("--token")
    ap.add_argument("--city", default="Bengaluru")
    ap.add_argument("--diet", default="veg")
    ap.add_argument("--budget", type=int, default=300)
    args = ap.parse_args()

    base = args.base.rstrip("/")
    token = get_token(base, args)
    print(f"Genie terminal chat @ {base} (profile: {args.city}, {args.diet}, budget {args.budget})")
    print("Type a message; 'quit' to exit.\n")

    thread = f"cli-{int(time.time())}"
    while True:
        try:
            message = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not message or message.lower() in {"quit", "exit"}:
            break
        r = httpx2.post(
            f"{base}/api/chat",
            headers={"Authorization": f"Bearer {token}"},
            json={"message": message, "thread_id": thread},
            timeout=180,
        )
        if r.status_code != 200:
            print(f"genie> [error {r.status_code}] {r.text[:300]}\n")
            continue
        data = r.json()
        for tc in data["tool_calls"]:
            mark = "ok " if tc["ok"] else "ERR"
            print(f"  [tool {mark}] {tc['name']}({tc['args']}) -> {tc['summary'][:120]}")
        print(f"genie> {data['reply']}\n")


if __name__ == "__main__":
    sys.exit(main())