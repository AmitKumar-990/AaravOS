"""Approved calculator checks in an ephemeral, offline browser context."""

from pathlib import Path
from threading import Event
import re
from .coding import location


def exercise(folder: Path, entry: str, stop: Event) -> str:
    from playwright.sync_api import sync_playwright

    source = location(folder, entry)
    if not source.is_file() or not entry.endswith("/index.html"):
        raise ValueError("Expected a project index.html")
    origin = "https://project.invalid/"
    files: dict[str, bytes] = {}
    for path in source.parent.iterdir():
        if path.suffix not in (".html", ".css", ".js"):
            continue
        safe = location(folder, path.relative_to(folder).as_posix())
        if len(files) >= 32 or safe.stat().st_size > 256000:
            raise ValueError("Site size limit")
        files[origin + path.name] = safe.read_bytes()

    def serve(route):
        url = route.request.url
        if stop.is_set() or url not in files or route.request.method != "GET":
            return route.abort()
        mime = {"html": "text/html", "css": "text/css", "js": "text/javascript"}[
            url.rsplit(".", 1)[1]
        ]
        route.fulfill(
            body=files[url],
            content_type=mime + "; charset=utf-8",
            headers={
                "Content-Security-Policy": "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'",
                "X-Content-Type-Options": "nosniff",
            },
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", chromium_sandbox=True, timeout=12000)
        try:
            ctx = browser.new_context(offline=True, accept_downloads=False, service_workers="block")
            ctx.route("**/*", serve)
            ctx.route_web_socket("**/*", lambda ws: ws.close())
            errors = []
            ctx.on("weberror", lambda err: errors.append(True))
            for width, expression, expected in [(375, "7+5=", "12"), (1280, "9-6=", "3")]:
                if stop.is_set():
                    raise InterruptedError
                page = ctx.new_page()
                page.set_default_timeout(3000)
                page.set_viewport_size({"width": width, "height": 800})
                page.goto(origin + "index.html", wait_until="domcontentloaded")
                if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                    raise ValueError("Horizontal overflow")
                for digit in expression:
                    if stop.is_set():
                        raise InterruptedError
                    label = r"[-\u2212]" if digit == "-" else re.escape(digit)
                    page.locator("button").filter(
                        has_text=re.compile(r"^\s*" + label + r"\s*$")
                    ).click()
                page.wait_for_function(
                    """v => Array.from(document.querySelectorAll('input,output,[role=status],#display,.display')).some(e=> e.getClientRects().length && String(e.value ?? e.innerText).trim()===v)""",
                    arg=expected,
                )
                if errors:
                    raise ValueError("Browser script error")
                page.close()
        finally:
            browser.close()
    return "Verified 7+5=12 at 375px and 9-6=3 at 1280px"
