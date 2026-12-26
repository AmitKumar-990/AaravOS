from unittest.mock import patch
import pytest
from core.tools import run


def test_local_outputs(tmp_path):
    run(tmp_path, "draft", "owner@example.com\nSubject\nBody")
    run(tmp_path, "event", "2027-01-01 08:30\n60\nAppointment")
    folder = tmp_path / "workspace"
    assert "Subject: Subject" in next(folder.glob("*.eml")).read_text()
    assert "SUMMARY:Appointment" in next(folder.glob("*.ics")).read_text()
    with pytest.raises(ValueError):
        run(tmp_path, "event", "2027-01-01 08:30\n60\ntitle\nATTENDEE:bad")


@patch("core.windows.credential", return_value="person@gmail.com|test")
@patch("smtplib.SMTP_SSL")
def test_mail_scope(smtp, credential, tmp_path):
    client = smtp.return_value.__enter__.return_value
    client.send_message.return_value = {}
    body = "recipient@example.com\nSubject\nTest"
    with pytest.raises(PermissionError):
        run(tmp_path, "send-mail", "someone@gmail.com\n" + body)
    smtp.assert_not_called()
    run(tmp_path, "send-mail", "person@gmail.com\n" + body)
    assert client.send_message.call_count == 1
