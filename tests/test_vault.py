import subprocess
import sys
import uuid
from unittest.mock import patch

import pytest
import win32cred
from core.windows import credential


def test_vault_mismatch():
    with (
        patch.object(win32cred, "CredWrite"),
        patch.object(win32cred, "CredRead", return_value={"CredentialBlob": b""}),
        pytest.raises(ValueError, match="readback"),
    ):
        credential("sk-or-synthetic-only")


def test_vault_process_persistence():
    target = "AaravOS-Probe-" + uuid.uuid4().hex
    with pytest.raises(Exception) as missing:
        win32cred.CredRead(target, 1)
    assert missing.value.winerror == 1168
    synthetic = "sk-or-test-only-probe"
    read, write = win32cred.CredRead, win32cred.CredWrite
    with (
        patch.object(win32cred, "CredRead", lambda *_: read(target, 1)),
        patch.object(
            win32cred,
            "CredWrite",
            lambda record, flags: write(dict(record, TargetName=target), flags),
        ),
    ):
        try:
            credential(synthetic)
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import win32cred,sys; r=win32cred.CredRead(sys.argv[1],1); "
                    "sys.exit(int(r['Persist']!=2 or r['CredentialBlob']!='sk-or-test-only-probe'.encode('utf-16-le')))",
                    target,
                ],
                check=True,
            )
        finally:
            if credential() == synthetic:
                win32cred.CredDelete(target, 1)
