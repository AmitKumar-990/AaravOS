import subprocess
import threading
import pytest
from core.tools import run


def test_fix(tmp_path):
    name = "project/src/test.py"
    run(tmp_path, "create", name + "\nassert 1==2")
    with pytest.raises(subprocess.CalledProcessError):
        run(tmp_path, "test", name)
    assert "Backup" in run(tmp_path, "edit", name + "\nassert 1==1\nprint('verified')")
    assert "verified" in run(tmp_path, "test", name)
    assert "Exit 0" in run(tmp_path, "check", name)
    assert "verified" in run(tmp_path, "read", name)
    for bad in ["../x.py", "src/con/name.py", r"folder\file.py", "a/.git/config.py"]:
        with pytest.raises(ValueError):
            run(tmp_path, "create", bad + "\npass")


def test_cancel(tmp_path):
    run(tmp_path, "create", "long.py\nimport time\ntime.sleep(20)")
    stop = threading.Event()
    timer = threading.Timer(0.6, stop.set)
    timer.start()
    with pytest.raises(InterruptedError):
        run(tmp_path, "test", "long.py", stop)
    timer.join()
