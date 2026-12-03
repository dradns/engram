#!/usr/bin/env python3
"""M2.4 — load the Engram review UI in a real browser and take screenshots.

Optional: needs Playwright with Chromium (`pip install playwright && playwright install chromium`).
The PoC ran it from the lang-local virtualenv:
    /Users/dradns/Documents/deepseek-harness/default-workspace/lang-local/.venv/bin/python ui_smoke.py

It signs in through the same JSON session endpoints the SPA uses, injects the
session cookie into the browser, opens the deck and the review page, asserts the
deck name and a grading control are on screen, and saves screenshots next to
$WORKDIR.

Environment: ENGRAM_URL, ENGRAM_ADMIN_USER, ENGRAM_ADMIN_PASSWORD, DECK_PUBLIC_ID, OUT_DIR.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request


def login(base: str, username: str, password: str) -> list[dict]:
    """Returns Playwright cookie dicts for an authenticated session."""
    import http.cookiejar

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path, body=None, headers=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode())
        if body is not None:
            req.add_header("Content-Type", "application/json")
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        return opener.open(req, timeout=30)

    call("/api/v1/auth/session")
    csrf = next((c.value for c in jar if c.name == "csrf_double"), "")
    call("/api/v1/auth/login", {"username": username, "password": password}, {"X-CSRF-Token": csrf})
    return [{"name": c.name, "value": c.value, "domain": "127.0.0.1", "path": "/"} for c in jar]


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright is not installed; skipping the browser check", file=sys.stderr)
        return 2

    base = os.environ.get("ENGRAM_URL", "http://127.0.0.1:8081").rstrip("/")
    out_dir = os.environ.get("OUT_DIR", "/tmp/engram-migration/poc")
    deck_id = os.environ.get("DECK_PUBLIC_ID", "")
    if not deck_id:
        print("DECK_PUBLIC_ID is required", file=sys.stderr)
        return 2
    cookies = login(base, os.environ["ENGRAM_ADMIN_USER"], os.environ["ENGRAM_ADMIN_PASSWORD"])

    os.makedirs(out_dir, exist_ok=True)
    problems = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_cookies(cookies)
        page = context.new_page()

        page.goto(base + "/", wait_until="networkidle")
        page.screenshot(path=f"{out_dir}/ui-home.png", full_page=True)
        print("home title:", page.title())
        body = page.inner_text("body")
        if "chin_550" not in body:
            problems.append("deck name missing on the home page")

        page.goto(f"{base}/decks/{deck_id}", wait_until="networkidle")
        page.screenshot(path=f"{out_dir}/ui-deck.png", full_page=True)
        print("deck page loaded")

        page.goto(f"{base}/review?deck={deck_id}", wait_until="networkidle")
        page.wait_for_timeout(1500)
        page.screenshot(path=f"{out_dir}/ui-review-question.png", full_page=True)
        question_text = page.inner_text("body")
        print("review page (question):", question_text[:200].replace("\n", " | "))

        # Reveal the answer: the four FSRS ratings only exist after the answer side is shown.
        revealed = False
        for selector in ("button:has-text('显示答案')", "button:has-text('Show answer')",
                         "button:has-text('Antwort')", "[data-testid=show-answer]"):
            try:
                page.locator(selector).first.click(timeout=2000)
                revealed = True
                break
            except Exception:
                continue
        if not revealed:
            problems.append("could not find the show-answer control")
        page.wait_for_timeout(1200)
        page.screenshot(path=f"{out_dir}/ui-review-answer.png", full_page=True)
        answer_text = page.inner_text("body")
        print("review page (answer):", answer_text[:200].replace("\n", " | "))
        lowered = answer_text.lower()
        rating_words = ("again", "hard", "good", "easy", "重来", "困难", "良好", "简单")
        if not all(any(w in lowered for w in pair) for pair in
                   (("again", "重来"), ("hard", "困难"), ("good", "良好"), ("easy", "简单"))):
            problems.append("the four rating controls are not all on screen")

        # Grade the card from the UI, the same way a reader would.
        graded = False
        for selector in ("button:has-text('良好')", "button:has-text('Good')"):
            try:
                page.locator(selector).first.click(timeout=2000)
                graded = True
                break
            except Exception:
                continue
        page.wait_for_timeout(1200)
        page.screenshot(path=f"{out_dir}/ui-review-graded.png", full_page=True)
        print("graded from the UI:", graded)

        browser.close()

    if problems:
        print("UI problems:", "; ".join(problems))
        return 1
    print(f"UI OK: screenshots in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
