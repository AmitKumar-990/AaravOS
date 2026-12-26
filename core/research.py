import json
from urllib.parse import quote

import httpx


def research(query: str, transport: httpx.BaseTransport | None = None) -> str:
    with httpx.Client(transport=transport, timeout=10, trust_env=False) as client:
        with client.stream(
            "GET",
            "https://en.wikipedia.org/w/api.php",
            headers={
                "User-Agent": "AaravOS/0.0 (Windows desktop; local personal reference lookup)",
                "Accept-Encoding": "identity",
            },
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": 4,
                "format": "json",
                "formatversion": 2,
                "prop": "extracts",
                "exintro": 1,
                "explaintext": 1,
                "exchars": 600,
                "exlimit": 4,
            },
        ) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 100000:
                    raise ValueError("Response too large")
    document = json.loads(data)
    if "error" in document:
        raise ValueError("Search rejected")
    results = []
    for i, page in enumerate(document.get("query", {}).get("pages", [])[:3], 1):
        link = "https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_"), safe="")
        results.append(
            f"[{i}] {link} \u2014 "
            + " ".join(page["title"].split())
            + "\n"
            + " ".join(page.get("extract", "").split())[:700]
        )
    return "Wikipedia contributors / CC BY-SA • External text\n" + "\n\n".join(
        results or ["No results"]
    )


def tutorials(query: str, transport: httpx.BaseTransport | None = None) -> str:
    """Retrieve chapter links and descriptions from the official tutorial index."""
    from html.parser import HTMLParser
    import re

    base = "https://docs.python.org/3/tutorial/"
    chapters: dict[str, list[str]] = {}

    class Index(HTMLParser):
        href = ""

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.href = dict(attrs).get("href") or ""

        def handle_endtag(self, tag):
            if tag == "a":
                self.href = ""

        def handle_data(self, data):
            name, sep, _ = self.href.partition("#")
            if re.fullmatch(r"[a-z0-9_-]+\.html", name) and data.strip():
                if not sep and re.match(r"\d+\. ", data):
                    chapters.setdefault(name, [data.strip()])
                elif sep and name in chapters:
                    chapters[name].append(data.strip())

    with (
        httpx.Client(transport=transport, trust_env=False, timeout=10) as client,
        client.stream("GET", base, headers={"Accept-Encoding": "identity"}) as response,
    ):
        response.raise_for_status()
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw.extend(chunk)
            if len(raw) > 500000:
                raise ValueError("Oversize index")
    parser = Index()
    parser.feed(raw.decode())
    rows = [(name, parts) for name, parts in chapters.items() if len(parts) > 1]
    start = 3 if query.casefold().startswith("more ") else 0
    if not rows[start:]:
        raise ValueError("No tutorial chapters")
    return "Python documentation / External text\n" + "\n\n".join(
        f"[{i}] {base}{name} \u2014 {parts[0]}\n" + " / ".join(parts[1:5])[:400]
        for i, (name, parts) in enumerate(rows[start : start + 3], 1)
    )
