#!/usr/bin/env python3
"""M2.3 — exercise Engram's read path, the review submit and the MCP server.

Reads the API key from ENGRAM_API_KEY and the base URL from ENGRAM_URL.
Prints every request/response pair trimmed to what matters, so the transcript
can be pasted into docs/MIGRATION_POC.md as evidence.

  REST: GET /api/v1/decks, GET /api/v1/review/due, POST /api/v1/review, GET /api/v1/stats/summary
  MCP:  initialize, tools/list, list_decks, get_due_cards, submit_review, get_stats
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("ENGRAM_URL", "http://127.0.0.1:8081").rstrip("/")
KEY = os.environ.get("ENGRAM_API_KEY", "")


def call(method: str, path: str, body=None, headers: dict[str, str] | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + KEY)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read()


def as_json(raw: bytes):
    text = raw.decode("utf-8", "replace")
    if "data:" in text:  # MCP answers as an SSE frame set
        payloads = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        return json.loads(payloads[-1]) if payloads else None
    return json.loads(text) if text.strip() else None


def trim(value, depth=0):
    """Cut long field bodies so the transcript stays readable."""
    if isinstance(value, dict):
        return {k: trim(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [trim(v, depth + 1) for v in value[:2]] + ([f"… {len(value) - 2} more"] if len(value) > 2 else [])
    if isinstance(value, str) and len(value) > 160:
        return value[:160] + "…"
    return value


def show(label: str, status: int, payload) -> None:
    print(f"\n### {label}  → HTTP {status}")
    print(json.dumps(trim(payload), indent=2, ensure_ascii=False)[:4000])


class MCP:
    def __init__(self) -> None:
        self.session = ""

    def post(self, payload: dict):
        headers = {"Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        status, resp_headers, raw = call("POST", "/mcp", payload, headers)
        self.session = resp_headers.get("Mcp-Session-Id") or self.session
        return status, as_json(raw)

    def initialize(self):
        status, body = self.post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "engram-migration-poc", "version": "0.1"}},
        })
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return status, body

    def request(self, msg_id: int, method: str, params: dict | None = None):
        payload = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            payload["params"] = params
        return self.post(payload)

    def tool(self, msg_id: int, name: str, arguments: dict):
        status, body = self.request(msg_id, "tools/call", {"name": name, "arguments": arguments})
        result = (body or {}).get("result") or {}
        content = result.get("content") or []
        text = content[0].get("text") if content else None
        return status, result, text


def main() -> int:
    if not KEY:
        print("ENGRAM_API_KEY is empty", file=sys.stderr)
        return 2
    problems = []

    # ---- REST reads -------------------------------------------------------
    status, _, raw = call("GET", "/api/v1/decks")
    decks = as_json(raw)
    show("REST GET /api/v1/decks", status, decks)
    if status != 200 or not decks.get("decks"):
        problems.append("deck list")
        return finish(problems)
    deck_id = decks["decks"][0]["id"]

    status, _, raw = call("GET", f"/api/v1/review/due?deck={deck_id}&limit=1")
    due = as_json(raw)
    show("REST GET /api/v1/review/due?limit=1", status, due)
    if status != 200 or not due.get("cards"):
        problems.append("due cards")
        return finish(problems)
    card = due["cards"][0]
    card_id = card.get("card_id") or card.get("id")
    version = card.get("version", card.get("state_version", 0))

    # ---- REST review submit ----------------------------------------------
    status, _, raw = call("POST", "/api/v1/review", {
        "card_id": card_id, "rating": 3, "expected_version": version, "elapsed_ms": 1500,
    })
    result = as_json(raw)
    show(f"REST POST /api/v1/review card={card_id} rating=3", status, result)
    if status != 200:
        problems.append("review submit")

    status, _, raw = call("GET", "/api/v1/stats/summary")
    show("REST GET /api/v1/stats/summary", status, as_json(raw))

    # ---- MCP --------------------------------------------------------------
    client = MCP()
    status, body = client.initialize()
    show("MCP initialize (tools/call ready)", status, body)
    if status != 200:
        problems.append("mcp initialize")
        return finish(problems)

    status, body = client.request(2, "tools/list")
    tools = [t["name"] for t in (((body or {}).get("result") or {}).get("tools") or [])]
    print(f"\n### MCP tools/list → HTTP {status}, {len(tools)} tools")
    print("  " + ", ".join(sorted(tools[:12])) + (" …" if len(tools) > 12 else ""))
    if not {"list_decks", "get_due_cards", "submit_review"} <= set(tools):
        problems.append("mcp tool set")

    status, mcp_result, text = client.tool(3, "list_decks", {})
    print(f"\n### MCP tools/call list_decks → HTTP {status}")
    print("  " + (text or json.dumps(trim(mcp_result)))[:600].replace("\n", "\n  "))

    status, _, text = client.tool(4, "get_due_cards", {"deck_id": deck_id, "limit": 1})
    print(f"\n### MCP tools/call get_due_cards → HTTP {status}")
    print("  " + (text or "")[:600].replace("\n", "\n  "))
    try:
        due_card = json.loads(text) if text else {}
    except json.JSONDecodeError:
        due_card = {}
    mcp_card = None
    cards = due_card.get("cards") if isinstance(due_card, dict) else None
    if cards:
        mcp_card = cards[0]
    else:
        problems.append("mcp get_due_cards returned no card")

    if mcp_card:
        mcp_id = mcp_card.get("card_id") or mcp_card.get("id")
        mcp_version = mcp_card.get("version", mcp_card.get("state_version", 0))
        status, _, text = client.tool(5, "submit_review", {
            "card_id": mcp_id, "rating": 4,
            "expected_version": mcp_version, "elapsed_ms": 900,
        })
        print(f"\n### MCP tools/call submit_review card={mcp_id} rating=4 → HTTP {status}")
        print("  " + (text or "")[:900].replace("\n", "\n  "))
        if status != 200:
            problems.append("mcp review submit")

    status, _, text = client.tool(6, "get_stats", {})
    print(f"\n### MCP tools/call get_stats → HTTP {status}")
    print("  " + (text or "")[:600].replace("\n", "\n  "))

    status, mcp_result, text = client.tool(7, "search_notes", {"deck_id": deck_id, "per_page": 1})
    print(f"\n### MCP tools/call search_notes (read) → HTTP {status}")
    print("  " + (text or "")[:400].replace("\n", "\n  "))

    return finish(problems)


def finish(problems: list[str]) -> int:
    if problems:
        print("\nFAILED steps: " + ", ".join(problems))
        return 1
    print("\nREST read + review submit and MCP read + review submit all succeeded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
