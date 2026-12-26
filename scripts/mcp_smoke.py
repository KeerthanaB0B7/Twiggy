"""End-to-end MCP smoke test with the official SDK client (what Inspector/Cursor do).

Flow: eval token -> initialize -> list_tools -> search -> menu -> add (allergen trap
rejected) -> cart -> preview -> place -> track -> cancel. Exits non-zero on failure.

Usage (server must be running):
    .venv/Scripts/python scripts/mcp_smoke.py [base_url]
"""
from __future__ import annotations

import asyncio
import sys

import httpx2
from mcp import types
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
EXPECTED_TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
    if not ok:
        sys.exit(1)


async def main() -> None:
    # 1. Eval token over REST
    async with httpx2.AsyncClient(timeout=30) as http:
        r = await http.post(
            f"{BASE}/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500},
        )
        r.raise_for_status()
        token = r.json()["token"]
    print(f"PASS: eval token issued")

    # 2. Connect with bearer token
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60) as http:
        async with streamable_http_client(f"{BASE}/mcp", http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                check("initialize", init.server_info.name == "twiggy", init.server_info.name)

                tools = (await session.list_tools()).tools
                names = {t.name for t in tools}
                check("list_tools has all 8", EXPECTED_TOOLS <= names, str(sorted(names)))
                check("tools have input schemas", all(t.input_schema for t in tools))

                async def call(name: str, args: dict):
                    return await session.call_tool(name, args)

                # 3. Search
                res = await call("search_restaurants", {"city": "Hyderabad", "veg": True, "limit": 20})
                data = res.structured_content
                check("search_restaurants", bool(data and data.get("results")), f"{len(data.get('results', []))} results")
                rid = data["results"][0]["id"]

                # 4-6. Find an open restaurant with a peanut dish (so the trap is testable),
                # add a safe veg dish, then verify the trap is rejected. Closed-by-hours
                # restaurants are skipped by attempting the add (server enforces IST hours).
                trap = None
                cart = None
                safe = None
                menu = None
                last_err = ""
                for candidate in [rid] + [r["id"] for r in data["results"][1:]]:
                    res = await call("get_menu", {"restaurant_id": candidate})
                    menu = res.structured_content
                    if not (menu and menu.get("dishes")):
                        continue
                    candidate_trap = next((d for d in menu["dishes"] if "peanut" in d["allergens"]), None)
                    candidate_safe = next((d for d in menu["dishes"] if d["veg_type"] == "veg" and "peanut" not in d["allergens"]), None)
                    if not (candidate_trap and candidate_safe):
                        continue
                    res = await call("add_to_cart", {"dish_id": candidate_safe["id"], "quantity": 1})
                    if res.is_error:
                        last_err = res.content[0].text[:100]
                        continue
                    rid, trap, safe, cart = candidate, candidate_trap, candidate_safe, res.structured_content
                    break
                check("get_menu", bool(menu and menu.get("dishes")), f"{len(menu['dishes'])} dishes at {rid}")
                check("add_to_cart", bool(cart) and cart["total"] == safe["price"], last_err or f"total {cart['total']}")

                # 6. Allergen trap must be rejected with a clear reason
                check("found a peanut dish for the trap", trap is not None)
                res = await call("add_to_cart", {"dish_id": trap["id"], "quantity": 1})
                check("allergen trap rejected", res.is_error and "peanut" in res.content[0].text, res.content[0].text[:100])

                # 7. view_cart
                res = await call("view_cart", {})
                check("view_cart", res.structured_content["item_count"] == 1)

                # 8. preview
                res = await call("preview_order", {"max_total": 500})
                prev = res.structured_content
                check("preview_order", bool(prev.get("confirmation_id")), f"total {prev['total']}")

                # 9. place with bad id must fail
                res = await call("place_order", {"confirmation_id": "bogus"})
                check("place without valid confirmation rejected", res.is_error, res.content[0].text[:60])

                # 10. place with the real id
                res = await call("place_order", {"confirmation_id": prev["confirmation_id"]})
                order = res.structured_content
                check("place_order", order and order["status"] == "PLACED", f"order {order['order_id'][:8]}")

                # 11. reuse must fail
                res = await call("place_order", {"confirmation_id": prev["confirmation_id"]})
                check("confirmation reuse rejected", res.is_error, res.content[0].text[:60])

                # 12. track
                res = await call("track_order", {"order_id": order["order_id"]})
                check("track_order", res.structured_content["status"] in ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"))

                # 13. cancel (allowed in PLACED/ACCEPTED)
                res = await call("cancel_order", {"order_id": order["order_id"]})
                check("cancel_order", res.structured_content["status"] == "CANCELLED")

    print("\nALL MCP SMOKE CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())