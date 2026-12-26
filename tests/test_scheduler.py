import json
from threading import Barrier
import pytest

from core import plans, projects, delegation
from core.engine import Engine
from core.store import Store
from core.tools import plan


@pytest.fixture
def batch(tmp_path, monkeypatch):
    folder = tmp_path / "workspace"
    folder.mkdir()
    (folder / "a.py").write_text("print(1)")
    s = Store(tmp_path)
    e = Engine(s)
    k = s.enqueue("local", "chat", "review")
    s.transition(k, "verifying")
    _, steps = plan(
        json.dumps(
            dict(
                reply="review",
                steps=[
                    dict(action="read", payload="a.py"),
                    dict(action="inspect", payload="a.py", independent=True),
                    dict(action="create", payload="ok.txt\ndone"),
                ],
            )
        )
    )
    plans.save(s, k, "", steps)
    plans.start(s, k)
    monkeypatch.setattr(projects, "workers", lambda: 2)
    yield e, k
    e.pool.shutdown()
    s.db.close()


def test_overlap_and_join(batch, monkeypatch):
    e, k = batch
    barrier = Barrier(2, timeout=4)
    run = delegation.run

    def synchronized(*args):
        if args[1] != "create":
            barrier.wait()
        return run(*args)

    monkeypatch.setattr(delegation, "run", synchronized)
    e.tick()
    first = e.key
    e.approve(first)
    assert e.key != first and not e.future and e.reserved
    with pytest.raises(ValueError):
        e.approve(first)
    e.approve(e.key)
    assert e.peer
    for f in (e.future, e.peer[1]):
        assert f.result(6)
    e.tick()
    assert e.s.get(k)["result"].startswith("2/3")
    e.tick()
    assert e.preview[2] == "create"
    e.approve(e.key)
    e.future.result(4)
    e.tick()
    assert e.s.get(k)["state"] == "completed"


def test_expired_pair(batch):
    e, k = batch
    e.tick()
    first = e.key
    e.approve(first)
    with e.s.db:
        e.s.db.execute("UPDATE tasks SET expires=0 WHERE id=?", (first,))
    with pytest.raises(ValueError):
        e.approve(e.key)
    e.tick()
    assert not e.peer and not e.future and e.s.get(k)["state"] == "cancelled"


def test_pressure_and_join(batch, monkeypatch):
    e, k = batch
    e.tick()
    e.approve(e.key)
    monkeypatch.setattr(projects, "workers", lambda: 1)
    e.approve(e.key)
    assert not e.future and not e.reserved
    e.tick()
    first = e.key
    e.toggle(first)
    e.tick()
    e.approve(e.key)
    assert not e.peer
    e.future.result(4)
    e.tick()
    e.tick()
    assert not e.preview
    e.toggle(first)
    e.tick()
    assert e.key == first
    e.cancel(True)
    e.tick()
    assert e.s.get(k)["state"] == "cancelled"


def test_restart_requires_fresh_approval(batch):
    e, k = batch
    e.tick()
    key = e.key
    e.approve(key)
    reopened = Store(e.s.root)
    try:
        assert all(reopened.get(i)["state"] == "interrupted" for i in (key, e.key))
        assert reopened.db.execute("SELECT COUNT(*) FROM read_pairs").fetchone()[0] == 1
    finally:
        reopened.db.close()


def test_specialist_switches(batch):
    from core.registry import registry

    e, k = batch
    e.permission("read", False)
    e.permission("agent:Coding", False)
    e2 = Engine(Store(e.s.root))
    try:
        with pytest.raises(ValueError, match="Specialist"):
            registry.require("inspect")
        assert registry.require("search").role == "Files"
        e2.permission("agent:Coding", True)
        assert registry.require("inspect")
        with pytest.raises(ValueError, match="disabled"):
            registry.require("read")
        e2.permission("read", True)
        assert registry.require("read")
        with pytest.raises(ValueError):
            e2.permission("agent:Unknown", True)
    finally:
        e2.pool.shutdown()
        e2.s.db.close()


def test_provider_switches(batch, monkeypatch):
    e, k = batch
    calls = []

    def secret(provider):
        calls.append(provider)
        return "fake"

    monkeypatch.setattr("core.engine.credential", secret)
    e.permission("provider:groq", False)
    assert "groq" not in e.configured() and "groq" not in calls
    e.permission("provider:groq", True)
    assert "groq" in e.configured()


def test_permission_invalidates_pair(batch):
    e, k = batch
    e.tick()
    e.approve(e.key)
    e.permission("agent:Coding", False)
    try:
        e.tick()
        assert e.s.get(k)["state"] == "cancelled" and not e.future
    finally:
        e.permission("agent:Coding", True)


@pytest.mark.parametrize("allowed", [True, False])
def test_replan(batch, monkeypatch, allowed):
    e, k = batch
    (e.s.root / "workspace" / "a.py").unlink()
    monkeypatch.setattr(projects, "workers", lambda: 1)
    e.tick()
    e.approve(e.key)
    with pytest.raises(FileNotFoundError):
        e.future.result(4)
    e.tick()
    assert e.s.get(k)["state"] == "failed"
    request = plans.replan(e.s, k)
    with pytest.raises(ValueError):
        plans.replan(e.s, k)
    assert not e.future
    monkeypatch.setattr("core.engine.credential", lambda **kw: "synthetic")
    proposal = (
        dict(action="search", payload="a.py")
        if allowed
        else dict(action="create", payload="ok.txt\nreplay")
    )
    monkeypatch.setattr("core.engine.cloud.request", lambda *a, **kw: ("recovery", [proposal]))
    e.tick()
    assert e.key == request and e.preview[2] == "chat" and "failed" in e.preview[3]
    e.approve(request)
    e.future.result(4)
    e.tick()
    if allowed:
        assert e.s.get(request)["state"] == "waiting"
        plans.start(e.s, request)
        e.tick()
        assert e.preview[2] == "search"
        e.approve(e.key)
        e.future.result(4)
        e.tick()
        assert e.s.get(request)["state"] == "completed"
    else:
        assert e.s.get(request)["state"] == "failed"
        with pytest.raises(ValueError):
            plans.replan(e.s, request)
    assert not (e.s.root / "workspace" / "ok.txt").exists()
    assert e.s.get(k)["state"] == "failed"


@pytest.mark.parametrize("op", ["create", "launch", "test", "browse", "edit"])
def test_no_parallel_side_effects(op):
    with pytest.raises(ValueError):
        plan(
            json.dumps(
                dict(
                    reply="",
                    steps=[
                        dict(action="read", payload="a.py"),
                        dict(action=op, payload="a.py", independent=True),
                    ],
                )
            )
        )
