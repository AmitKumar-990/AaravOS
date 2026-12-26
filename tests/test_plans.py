import pytest
from core.engine import Engine
from core.store import Store
from core import plans
from core.tools import plan


@pytest.fixture
def state(tmp_path):
    s = Store(tmp_path)
    e = Engine(s)
    k = s.enqueue("home", "chat", "build")
    s.transition(k, "verifying")
    yield s, e, k
    e.pool.shutdown()
    s.db.close()


def steps():
    return [
        dict(action="create", payload="demo/main.py\nprint(42)"),
        dict(action="inspect", payload="main.py"),
    ]


def complete(e):
    e.tick()
    assert e.preview
    e.approve(e.key)
    e.future.result(5)
    e.tick()


def test_plan(state):
    s, e, k = state
    sequence = steps()
    sequence[1] = dict(action="read", payload="demo/main.py")
    plans.save(s, k, "proposed", sequence)
    plans.start(s, k)
    complete(e)
    assert s.get(k)["state"] == "waiting" and "1/2" in s.get(k)["result"]
    complete(e)
    assert s.get(k)["state"] == "completed" and "2/2" in s.get(k)["result"]


def test_deny(state):
    s, e, k = state
    plans.save(s, k, "", steps())
    plans.start(s, k)
    e.tick()
    e.cancel()
    e.tick()
    assert s.get(k)["state"] == "cancelled"
    assert s.db.execute("SELECT COUNT(*) FROM tasks WHERE state='cancelled'").fetchone()[0] == 3


def test_atomic(state):
    s, e, k = state
    with pytest.raises(ValueError):
        plans.save(s, k, "", steps() + [dict(action="shell", payload="x")])
    assert not s.db.execute("SELECT * FROM plan_steps").fetchall()
    assert s.db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1


@pytest.mark.parametrize("action", ["[]", '"send-mail"', '"clipboard"'])
def test_bad(action):
    with pytest.raises(ValueError):
        plan('{"reply":"","steps":[{"action":' + action + ',"payload":"hello"}]}')


def test_cooldown(state):
    import time

    s, e, k = state
    with s.db:
        s.db.execute("INSERT INTO quota VALUES('groq',?)", (time.time() + 120,))
    after = Engine(s)
    assert not after.router.candidates({"groq": "test"})
    after.pool.shutdown()


def test_contract_restart(state):
    from core import delegation

    s, e, k = state
    plans.save(s, k, "", steps())
    reopened = Store(s.root)
    try:
        child = reopened.db.execute("SELECT child FROM plan_steps WHERE position=1").fetchone()[0]
        contract = delegation.load(reopened.db, child, "create")
        assert (contract.role, contract.risk, contract.seconds, contract.retries) == (
            "Files",
            "write",
            60,
            0,
        )
        with reopened.db:
            reopened.db.execute("UPDATE step_policy SET seconds=998 WHERE child=?", (child,))
        with pytest.raises(ValueError, match="contract"):
            plans.start(reopened, k)
        assert reopened.get(child)["state"] == "paused"
    finally:
        reopened.db.close()


def test_changed_permission(state):
    from core.registry import registry

    s, e, k = state
    plans.save(s, k, "", steps())
    plans.start(s, k)
    e.tick()
    registry.disabled.add("create")
    try:
        with pytest.raises(ValueError, match="disabled"):
            e.approve(e.key)
        assert not e.future and not (s.root / "workspace/demo/main.py").exists()
    finally:
        registry.disabled.discard("create")


def test_wrong_specialist(state, monkeypatch):
    from core import delegation

    s, e, k = state
    monkeypatch.setitem(delegation.SPECIALISTS, "Files", delegation.SPECIALISTS["Coding"])
    plans.save(s, k, "", steps())
    plans.start(s, k)
    e.tick()
    e.approve(e.key)
    with pytest.raises(ValueError, match="specialist"):
        e.future.result(5)
    e.tick()
    assert s.get(k)["state"] == "failed"
    assert not (s.root / "workspace/demo/main.py").exists()


def test_late_worker(state, monkeypatch):
    from core import delegation
    from threading import Event

    s, e, k = state
    contract = delegation.policy("create")
    now = [0]
    monkeypatch.setattr(delegation, "monotonic", lambda: now[0])

    def slow(*args):
        now[0] = 61
        assert args[3].is_set()
        return "late"

    monkeypatch.setattr(delegation, "run", slow)
    with pytest.raises(TimeoutError):
        delegation.execute(contract, s.root, "create", "", Event(), print)
    with pytest.raises(ValueError, match="policy"):
        delegation.execute(contract, s.root, "read", "", Event(), print)


def test_missing_recovery_evidence_blocks_successor(state):
    s, e, k = state
    plans.save(s, k, "", steps())
    plans.start(s, k)
    complete(e)
    with s.db:
        s.db.execute("DELETE FROM evidence")
    e.tick()
    assert s.get(k)["state"] == "unverified"
    assert not e.preview and not e.future
