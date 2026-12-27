"""Diagnose the Perchance Turnstile handshake."""

from __future__ import annotations

import time

from playwright.sync_api import sync_playwright

URL = "https://perchance.org/ai-text-to-image-generator"
EMBED = "image-generation.perchance.org"

with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=False, args=["--disable-blink-features=AutomationControlled"]
    )
    context = browser.new_context(
        viewport={"width": 1280, "height": 900},
        device_scale_factor=2,
        locale="en-IN",
    )
    context.add_init_script(
        "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
    )
    context.route(
        f"https://{EMBED}/embed*",
        lambda route: route.continue_(
            headers={**dict(route.request.headers), "referer": URL}
        ),
    )
    page = context.new_page()
    page.on("console", lambda msg: print("CONSOLE", msg.type, msg.text[:300]))
    page.on(
        "response",
        lambda r: print("RESP", r.status, r.url[:160])
        if any(k in r.url for k in ("challenge", "turnstile", "cloudflare", "embed"))
        else None,
    )
    page.on(
        "requestfailed",
        lambda r: print("FAILED", r.url[:180], r.failure),
    )
    page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(4000)
    print("TITLE", page.title())
    for frame in page.frames:
        print("FRAME", frame.url[:180])
    app = None
    for frame in page.frames[1:]:
        try:
            if frame.locator("#generateButtonEl").count() == 1:
                app = frame
                break
        except Exception:
            pass
    print("APP", app.url if app else None)
    if app is None:
        raise SystemExit("no app frame")
    textarea = app.locator("textarea.paragraph-input:visible").first
    textarea.fill("professional editorial photograph of a farmer filling a paper form in rural India, square")
    print("STYLES", app.locator("select").count())
    app.locator("#generateButtonEl").click(timeout=30_000)
    for second in range(1, 13):
        page.wait_for_timeout(5000)
        embed_text = []
        for frame in page.frames:
            if EMBED not in (frame.url or ""):
                continue
            try:
                body = " ".join((frame.locator("body").inner_text() or "").split())
            except Exception:
                continue
            if body:
                embed_text.append(body[:400])
        print(f"T+{second*5}s", "EMBED:", embed_text)
        if any("verification" in t.lower() or "failed" in t.lower() for t in embed_text):
            break
    page.screenshot(path=r"C:\Users\mohit\OneDrive\Desktop\Agent_j\perchance_diag.png", full_page=False)
    browser.close()
