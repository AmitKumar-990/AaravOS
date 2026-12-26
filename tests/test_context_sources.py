import json
from core.store import Store
from core.engine import Engine
from core.browser import compare


def test_long_memory_restart(tmp_path):
    s = Store(tmp_path)
    s.message("A", "user", "opening")
    s.message("A", "preference", "dark theme")
    s.message("A", "project", "keep SQLite")
    for i in range(550):
        s.message("A", "assistant", f"paragraph {i} " + "word " * 100)
    s.message("A", "user", "token=private")
    s.message("B", "assistant", "other session")
    key = s.enqueue("A", "read", "example.py")
    s.db.close()
    s = Store(tmp_path)
    e = Engine(s)
    try:
        digest = s.digest("A")
        assert "#1 user — opening" in digest and "#554 user — [redacted]" in digest
        assert "keep SQLite" in digest and "dark theme" in digest
        assert "other session" not in digest and "private" not in digest
        assert len(digest) < 4500 and s.history("A", limit=600)[0]["body"] == "opening"
        assert s.get(key)["state"] == "queued"
        request = e.submit("A", "chat", "paragraph")
        payload = s.get(request)["payload"]
        records = json.loads(payload.split(": ", 1)[1].split("\nRequest:")[0])
        assert len(records) <= 14 and all(len(m["body"]) <= 350 for m in records)
        assert "keep SQLite" in payload and "private" not in payload
        e.tick()
        assert e.key == key and e.preview[2] == "read"
        e.cancel()
    finally:
        e.pool.shutdown()
        s.db.close()


def test_compare():
    records = [
        dict(source="https://example.com", title="A", headings=["Shared", "First"], excerpt="One"),
        dict(
            source="https://docs.python.org",
            title="B",
            headings=["SHARED", "Second"],
            excerpt="Two",
        ),
    ]
    result = compare(records)
    assert "Shared headings: shared" in result
    assert "Unique headings: first" in result and "Unique headings: second" in result
    assert "[1] https://example.com" in result and "[2] https://docs.python.org" in result
