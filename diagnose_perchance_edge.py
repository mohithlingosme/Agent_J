"""Try Perchance in a persistent Edge profile."""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "https://perchance.org/ai-text-to-image-generator"
EMBED = "image-generation.perchance.org"
PROFILE = Path(r"C:\Users\mohit\OneDrive\Desktop\Agent_j\.edge-perchance-profile")

with sync_playwright() as p:
    context = p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE),
        channel="msedge",
        headless=False,
        viewport={"width": 1280, "height": 900},
        locale="en-IN",
        args=["--disable-blink-features=AutomationControlled"],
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
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(5000)
    print("TITLE", page.title())
    for frame in page.frames:
        print("FRAME", frame.url[:160])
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
        context.close()
        raise SystemExit("no app frame")
    textarea = app.locator("textarea.paragraph-input:visible").first
    textarea.fill("professional editorial photograph of a farmer filling a paper form in rural India, square")
    app.locator("#generateButtonEl").click(timeout=30_000)
    for second in range(1, 19):
        page.wait_for_timeout(5000)
        texts = []
        for frame in page.frames:
            if EMBED not in (frame.url or ""):
                continue
            try:
                body = " ".join((frame.locator("body").inner_text() or "").split())
            except Exception:
                continue
            if body:
                texts.append(body[:160])
        print(f"T+{second*5}s", texts)
        if any("anti-bot" in t.lower() or "failed" in t.lower() for t in texts):
            break
    page.screenshot(path=r"C:\Users\mohit\OneDrive\Desktop\Agent_j\perchance_edge.png")
    context.close()
