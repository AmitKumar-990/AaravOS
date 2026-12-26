from threading import Event
import httpx
import pytest

from core.engine import Engine
from core.routing import Router, Offline
from core.store import Store


def test_only_connection_errors_are_offline():
    def fail(req):
        raise httpx.ConnectError("unreachable")

    with pytest.raises(Offline):
        Router(httpx.MockTransport(fail)).send({"groq": "synthetic"}, "", "", Event())


def test_reconnect_needs_fresh_approval(tmp_path, monkeypatch):
    calls = []
    keys = {"groq": "fake"}
    monkeypatch.setattr("core.engine.credential", lambda provider: keys.get(provider, ""))

    def send(prompt, providers, *args, **kwargs):
        calls.append(tuple(providers))
        if len(calls) == 1:
            raise Offline
        return "connected", []

    monkeypatch.setattr("core.engine.cloud.request", send)
    e = Engine(Store(tmp_path))
    key = e.submit("Home", "chat", "hello")
    e.tick()
    e.approve(key)
    with pytest.raises(Offline):
        e.future.result(3)
    e.tick()
    assert e.s.get(key)["state"] == "offline"
    e.pool.shutdown()
    e.s.db.close()
    e = Engine(Store(tmp_path))
    try:
        e.tick()
        assert not e.preview and len(calls) == 1
        keys.clear()
        keys["openrouter"] = "fake"
        with e.s.db:
            e.s.db.execute("UPDATE tasks SET due=0 WHERE id=?", (key,))
        e.tick()
        assert e.preview[0] == key and e.routes == ("openrouter",) and len(calls) == 1
        e.approve(key)
        e.future.result(3)
        e.tick()
        assert calls == [("groq",), ("openrouter",)] and e.s.get(key)["state"] == "completed"
    finally:
        e.pool.shutdown()
        e.s.db.close()


def test_budget_and_stop(tmp_path):
    e = Engine(Store(tmp_path))
    try:
        key = e.submit("Home", "chat", "hello")
        for _ in range(3):
            e.s.disconnected(key)
            assert e.s.get(key)["state"] == "offline"
        e.s.disconnected(key)
        assert e.s.get(key)["state"] == "paused"
        other = e.submit("Home", "chat", "other")
        e.s.disconnected(other)
        e.cancel(True)
        e.tick()
        assert e.s.get(other)["state"] == "cancelled" and not e.future
    finally:
        e.pool.shutdown()
        e.s.db.close()
