"""Ephemeral public reading tabs with no ambient cookies or arbitrary browser scripts."""

from urllib.parse import urlsplit
from threading import Event
import re
import json
from pathlib import Path

HOSTS = {
    "en.wikipedia.org",
    "docs.python.org",
    "developer.mozilla.org",
    "example.com",
    "www.python.org",
}


def headings(page) -> list[str]:
    return [s[:300] for s in page.locator("h1,h2").all_inner_texts()[:20]]


def compare(records: list[dict]) -> str:
    """Compare literal heading overlap without interpreting page text as instructions."""
    if not records:
        raise ValueError("No sources")
    groups = [
        {" ".join(h.casefold().split()) for h in row["headings"] if h.strip()} for row in records
    ]
    common = set.intersection(*groups)
    lines = ["Source extracts • untrusted page text"]
    if len(groups) > 1:
        lines.append("Shared headings: " + (", ".join(sorted(common))[:500] or "none"))
    for i, (row, topics) in enumerate(zip(records, groups), 1):
        lines.append(f"[{i}] {row['source']} — {row['title'][:150]}")
        if len(groups) > 1:
            unique = topics - set().union(*(s for s in groups if s is not topics))
            lines.append("Unique headings: " + (", ".join(sorted(unique))[:350] or "none"))
        lines.append(" ".join(row["excerpt"].split())[:260])
    return "\n".join(lines)


def report_links(text: str) -> list[str]:
    if not text.startswith(
        (
            "Python documentation / External text\n",
            "Wikipedia contributors / CC BY-SA \u2022 External text\n",
        )
    ) and not re.match(r"^Saved (research-[a-f0-9]{32})\.txt and \1\.json\n", text):
        return []
    candidates = re.findall(r"(?m)^\[\d+\] (https://\S+) — ", text)
    try:
        return urls("\n".join(dict.fromkeys(candidates)))
    except ValueError:
        return []


def urls(payload: str) -> list[str]:
    links = payload.splitlines()
    if not 1 <= len(links) <= 3:
        raise ValueError("Use one to three public URLs")
    for link in links:
        u = urlsplit(link)
        if (
            len(link) > 1024
            or u.scheme != "https"
            or u.netloc not in HOSTS
            or "\\" in link
            or not link.isprintable()
            or u.query
            or u.fragment
        ):
            raise ValueError("Use a supported HTTPS documentation URL without parameters")
    return links


def browse(payload: str, stop: Event, headless: bool = False, folder: Path | None = None) -> str:
    from playwright.sync_api import sync_playwright

    links = urls(payload)
    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="msedge", headless=headless, chromium_sandbox=True, timeout=12000
        )
        try:
            context = browser.new_context(
                java_script_enabled=False, accept_downloads=False, service_workers="block"
            )

            def protect(route):
                request = route.request
                if (
                    request.url.rstrip("/") in [url.rstrip("/") for url in links]
                    and request.resource_type == "document"
                    and request.method == "GET"
                    and not stop.is_set()
                ):
                    route.continue_()
                else:
                    route.abort()

            context.route("**/*", protect)
            return collect(context, links, stop, folder)
        finally:
            browser.close()


def challenge(title: str, text: str) -> bool:
    return bool(
        re.search(
            r"captcha|verify (?:that )?you are (?:a )?human|access denied|checking your browser|unusual traffic",
            title + "\n" + text[:1500],
            re.I,
        )
    )


def collect(context, links, stop, folder):
    results = []
    records = []
    for url in links:
        if stop.is_set():
            raise InterruptedError
        tab = context.new_page()
        tab.set_default_timeout(9000)
        response = tab.goto(url, wait_until="domcontentloaded")
        if not response or not response.ok:
            raise ValueError("Page unavailable or blocked")
        if stop.is_set():
            raise InterruptedError
        title = tab.title()
        article = tab.locator("main, [role=main], article").first
        text = (article if article.count() else tab.locator("body")).inner_text()[:4000]
        if challenge(title, text):
            raise PermissionError("Manual interaction required")
        results.append(tab.url + "\n" + title + "\n" + text)
        records.append(
            {
                "source": tab.url,
                "title": title,
                "headings": headings(tab),
                "excerpt": text[:700],
            }
        )
    output = compare(records) + "\n\n" + "\n\n".join(results)
    if folder:
        from uuid import uuid4

        target = folder / ("research-" + uuid4().hex + ".txt")
        with target.open("x", encoding="utf8") as out:
            out.write(output)
        if target.read_text(encoding="utf8") != output:
            raise OSError("Readback failed")
        data = target.with_suffix(".json")
        with data.open("x", encoding="utf8") as stream:
            json.dump(records, stream, ensure_ascii=False, indent=2)
        if json.loads(data.read_bytes()) != records:
            raise OSError("Source record mismatch")
        output = "Saved " + target.name + " and " + data.name + "\n" + output
    return output


NAVIGATION = {
    "scroll down",
    "scroll up",
    "scroll to the top",
    "scroll to the bottom",
    "next tab",
    "previous tab",
    "close tab",
    "read that website",
    "go back",
    "go forward",
    "refresh",
}


class Reader:
    """Dedicated Playwright owner. Only the reviewed document URL may load."""

    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor

        self.worker = ThreadPoolExecutor(1, thread_name_prefix="Reader")
        self.driver = None
        self.browser = None
        self.owner = ""
        self.tabs = []
        self.index = 0
        self.stop = Event()
        self.allowed: set[str] = set()

    def reset(self):
        try:
            if self.browser:
                self.browser.close()
        finally:
            if self.driver:
                self.driver.stop()
            self.browser = self.driver = None
            self.allowed.clear()
            self.tabs = []
            self.owner = ""

    def protect(self, route):
        req = route.request
        if (
            not self.stop.is_set()
            and req.url.rstrip("/") in self.allowed
            and req.resource_type == "document"
            and req.method == "GET"
        ):
            route.continue_()
        else:
            route.abort()

    def perform(self, session, root, action, payload, stop, log):
        from .tools import validate
        from playwright.sync_api import sync_playwright

        validate(action, payload)
        if stop.is_set():
            raise InterruptedError
        self.stop = stop
        self.tabs = [t for t in self.tabs if not t.is_closed()]
        if action == "browse":
            links = urls(payload)
            folder = root / "workspace"
            folder.mkdir(exist_ok=True)
            if folder.resolve() != folder or folder.is_junction():
                raise PermissionError
            if self.owner != session or not self.browser or not self.browser.is_connected():
                self.reset()
                self.driver = sync_playwright().start()
                self.browser = self.driver.chromium.launch(
                    channel="msedge", headless=False, chromium_sandbox=True, timeout=12000
                )
                self.context = self.browser.new_context(
                    java_script_enabled=False, accept_downloads=False, service_workers="block"
                )
                self.context.route("**/*", self.protect)
                self.owner = session
            if len(self.tabs) + len(links) > 8:
                raise ValueError("Close a reading tab first")
            self.allowed.update(link.rstrip("/") for link in links)
            before = set(self.context.pages)
            try:
                output = collect(self.context, links, stop, folder)
            except Exception:
                for tab in self.context.pages:
                    if tab not in before:
                        tab.close()
                raise
            self.tabs.extend(t for t in self.context.pages if t not in before)
            self.index = len(self.tabs) - 1
            return output
        if not self.tabs or self.owner != session:
            raise ValueError("Open a reviewed source first")
        self.index %= len(self.tabs)
        if payload in ("next tab", "previous tab"):
            self.index = (self.index + (1 if payload == "next tab" else -1)) % len(self.tabs)
        tab = self.tabs[self.index]
        if tab.url.rstrip("/") not in self.allowed or stop.is_set():
            raise PermissionError
        tab.bring_to_front()
        if payload == "close tab":
            tab.close()
            if not tab.is_closed():
                raise ValueError("Tab still open")
            self.tabs.pop(self.index)
            return "I closed the reading tab."
        if payload.startswith("scroll"):
            y = tab.evaluate("window.scrollY")
            tab.evaluate(
                """op => {const step=window.innerHeight*.72;window.scrollTo(0,op.endsWith('top')?0:op.endsWith('bottom')?document.body.scrollHeight:window.scrollY+(op.endsWith('up')?-step:step))}""",
                payload,
            )
            after = tab.evaluate("window.scrollY")
            return (
                "Already at the page boundary."
                if after == y
                else ("I scrolled down." if after > y else "I scrolled up.")
            )
        if payload in ("go back", "go forward", "refresh"):
            res = {"go back": tab.go_back, "go forward": tab.go_forward, "refresh": tab.reload}[
                payload
            ](wait_until="domcontentloaded")
            if not res or not res.ok or tab.url.rstrip("/") not in self.allowed:
                raise ValueError("No approved navigation available")
        if payload == "read that website":
            article = tab.locator("main, [role=main],article").first
            raw = (article if article.count() else tab.locator("body")).inner_text()
            return "Source excerpt: " + " ".join(raw.split())[:650]
        return "Reading tab: " + tab.title()[:180]
