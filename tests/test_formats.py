from threading import Event
import pytest
from core.tools import run, validate
from core.browser import browse


@pytest.mark.parametrize("extension", ["pdf", "docx", "pptx", "xlsx", "csv", "md", "txt"])
def test_document(tmp_path, extension):
    name = "test." + extension
    run(tmp_path, "document", name + "\nExample\nApril,25")
    assert "Example" in run(tmp_path, "preview", name)
    assert "Example" in run(tmp_path, "summary", name)
    run(tmp_path, "convert", name + "\noutput.txt")
    assert "Example" in run(tmp_path, "preview", "output.txt")
    with pytest.raises(FileExistsError):
        run(tmp_path, "document", name + "\nAnother")


def test_chart(tmp_path):
    from zipfile import ZipFile

    run(tmp_path, "document", "data.xlsx\nMonth,Count\nMay,23\nJune,33")
    with ZipFile(tmp_path / "workspace/data.xlsx") as z:
        assert "xl/charts/chart1.xml" in z.namelist()


def test_browser_limits():
    for url in [
        "http://example.com",
        "file:///private.txt",
        "https://example.com@other.site",
        "https://localhost",
        "https://example.com/?secret",
    ]:
        with pytest.raises(ValueError):
            validate("browse", url)


@pytest.mark.skipif(__import__("os").getenv("AARAV_LIVE") != "1", reason="opt-in live network")
def test_live_browser(tmp_path):
    assert "Example Domain" in browse("https://example.com/", Event(), True, tmp_path)
    assert list(tmp_path.glob("research-*.txt"))
    import json

    record = json.loads(next(tmp_path.glob("research-*.json")).read_bytes())[0]
    assert record["source"] == "https://example.com/" and record["title"] == "Example Domain"
    assert record["excerpt"] and isinstance(record["headings"], list)
    from core.results import verify

    folder = tmp_path / "workspace"
    folder.mkdir()
    for path in tmp_path.glob("research-*"):
        path.rename(folder / path.name)
    report = next(folder.glob("research-*.txt"))
    data = report.with_suffix(".json")
    raw = f"Saved {report.name} and {data.name}\n" + report.read_text(encoding="utf8")
    assert verify(tmp_path, "browse", "https://example.com/", raw).evidence.level == "verified"
    data.write_text("[]")
    with pytest.raises(ValueError, match="Report mismatch"):
        verify(tmp_path, "browse", "https://example.com/", raw)


def test_edge_headings():
    from playwright.sync_api import sync_playwright
    from core.browser import headings
    from core.browser import challenge

    assert challenge("Please wait", "Verify that you are a human")
    assert challenge("Access denied", "")
    assert not challenge("Public documentation", "Python reference")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True, chromium_sandbox=True)
        try:
            page = browser.new_page(java_script_enabled=False)
            page.set_content("<h1>Overview</h1><h2>Details</h2>")
            assert headings(page) == ["Overview", "Details"]
        finally:
            browser.close()


def test_js_and_git(tmp_path):
    name = "project/demo.js"
    run(tmp_path, "create", name + "\nconsole.log('example')")
    assert "Exit 0" in run(tmp_path, "check", name)
    assert "Exit 0" in run(tmp_path, "git-init", name)
    assert "demo.js" in run(tmp_path, "git-status", name)
