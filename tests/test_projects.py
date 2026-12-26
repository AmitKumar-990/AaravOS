import pytest
from unittest.mock import patch
from core.tools import run
from core.projects import workers
from core.store import Store
from core.engine import Engine
import subprocess


def test_project(tmp_path):
    manifest = 'demo\n{"src/main.py":"def hello(): pass","site/index.html":"<main>Hello</main>","api/schema.sql":"SELECT 1"}'
    assert "3 files" in run(tmp_path, "project", manifest)
    assert "hello" in run(tmp_path, "outline", "demo")
    with pytest.raises(FileExistsError):
        run(tmp_path, "project", manifest)
    for paths in ['{"../x.py":"hi"}', '{"f.py":"hi","F.py":"bye"}', '{"f.py":false}']:
        with pytest.raises(ValueError):
            run(tmp_path, "project", "other\n" + paths)
    assert not (tmp_path / "workspace/other").exists()


def test_rollback(tmp_path):
    run(tmp_path, "create", "src/a.py\nx=1")
    run(tmp_path, "edit", "src/a.py\nx=2")
    backup = next((tmp_path / "workspace/src").glob("*.bak"))
    run(tmp_path, "restore", "src/" + backup.name)
    assert run(tmp_path, "read", "src/a.py") == "x=1"
    assert len(list(backup.parent.glob("*.bak"))) == 2


def test_pressure():
    with (
        patch("core.projects.psutil.virtual_memory") as memory,
        patch("core.projects.psutil.cpu_percent", return_value=10),
    ):
        memory.return_value.available = 2000 * 1024**2
        assert workers() == 2
        memory.return_value.available = 300 * 1024**2
        assert workers() == 1


@pytest.mark.parametrize("changed", [False, True])
def test_repair(tmp_path, changed):
    store = Store(tmp_path)
    e = Engine(store)
    run(tmp_path, "create", "bad.py\nx=")
    key = e.submit("home", "check", "bad.py")
    e.tick()
    e.approve(key)
    with pytest.raises(subprocess.CalledProcessError):
        e.future.result(6)
    e.tick()
    assert "SyntaxError" in store.get(key)["result"]
    repair = e.repair(key)
    with pytest.raises(ValueError):
        e.repair(key)
    with (
        patch("core.engine.credential", return_value="test"),
        patch(
            "core.engine.cloud.request",
            return_value=("repair", [dict(action="edit", payload="bad.py\nx=1")]),
        ),
    ):
        for action in ["chat", "edit", "check"]:
            e.tick()
            assert e.preview[2] == action
            if action == "edit" and changed:
                path = tmp_path / "workspace" / "bad.py"
                path.write_bytes(b"x=42\r\n")
                e.approve(e.key)
                with pytest.raises(ValueError, match="Source changed"):
                    e.future.result(5)
                e.tick()
                assert store.get(repair)["state"] == "failed"
                assert path.read_bytes() == b"x=42\r\n" and not list(path.parent.glob("*.bak"))
                assert not store.db.execute("SELECT 1 FROM tasks WHERE state='queued'").fetchone()
                e.pool.shutdown()
                store.db.close()
                return
            e.approve(e.key)
            e.future.result(5)
            e.tick()
    assert store.get(repair)["state"] == "completed"
    assert run(tmp_path, "read", "bad.py") == "x=1"
    e.pool.shutdown()
    store.db.close()
