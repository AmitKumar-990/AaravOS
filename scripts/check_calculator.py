"""Publish the bundled example in isolation and verify the resulting site with Edge."""

import sys
import tempfile
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path.cwd()))
from core.tools import run
from core.results import verify


def check():
    with tempfile.TemporaryDirectory(dir=Path("cache").resolve()) as folder:
        root = Path(folder)
        files = {
            name: (Path("examples/calculator") / name).read_text(encoding="utf8")
            for name in ("index.html", "app.js")
        }
        payload = "calculator\n" + json.dumps(files)
        result = run(root, "project", payload)
        print(verify(root, "project", payload, result).evidence)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", chromium_sandbox=True)
            page = browser.new_page(viewport={"width": 390, "height": 740})
            page.goto((root / "workspace/calculator/index.html").as_uri())
            for keys, answer in [
                ("1.5+2=", "3.5"),
                ("9-4=", "5"),
                ("8/2=", "4"),
                ("1/0=", "Error"),
                ("250*12=", "3000"),
            ]:
                for key in "C" + keys:
                    page.get_by_role("button", name=key, exact=True).click(timeout=4000)
                assert page.locator("output").inner_text() == answer
                print(keys, answer)
            page.screenshot(path="docs/screens/upgrade/Calculator.png")
            browser.close()


if __name__ == "__main__":
    check()
