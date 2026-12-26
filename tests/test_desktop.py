from unittest.mock import patch
import pytest

from core.desktop import executable
from core.tools import validate, run


@pytest.mark.parametrize("op", ["open-code", "open-antigravity"])
def test_source_target(tmp_path, op):
    run(tmp_path, "create", "demo/main.py\nprint(42)")
    with (
        patch("core.desktop.executable", return_value=executable("Notepad")),
        patch("core.desktop.subprocess.Popen") as launch,
    ):
        launch.return_value.wait.return_value = 0
        run(tmp_path, op, "demo/main.py" + (":4" if op == "open-code" else ""))
        args = launch.call_args.args[0]
        assert args[1:] == (
            ["--goto", str(tmp_path / "workspace/demo/main.py") + ":4"]
            if op == "open-code"
            else [str(tmp_path / "workspace/demo/main.py")]
        )
    with pytest.raises(ValueError):
        validate(op, "../secret.py")


def test_launch_boundary(tmp_path):
    for target in ["cmd.exe", "calc & shutdown", r"..\test.exe"]:
        with pytest.raises(ValueError):
            validate("launch", target)
    with patch("core.desktop.subprocess.Popen") as start:
        start.return_value.wait.return_value = 0
        run(tmp_path, "launch", "Notepad")
        start.assert_called_once_with(
            [str(executable("Notepad"))], cwd=executable("Notepad").parent, shell=False
        )
