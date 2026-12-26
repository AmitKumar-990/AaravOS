from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from core import voice


class VoiceControls(TestCase):
    def test_keep_dictation_case(self):
        command = 'Aarav open Notepad and type "Hello Amit"'
        self.assertEqual(voice.wake_result(command.encode()), command)

    def test_ambient_speech_cannot_dispatch(self):
        for raw in (b"Aarav", b"Aarav open Calculator", b"open Edge", b"confirm"):
            self.assertFalse(voice.wake_result(raw, True))

    def test_stop_commands(self):
        for raw, expected in ((b"Aarav emergency stop.", "emergency"),
                              (b"Hey Aarav stop speaking", "interrupt")):
            self.assertEqual(voice.wake_result(raw, True), expected)
            stop, halt = Event(), Mock()
            with patch.object(voice, "wake", return_value=expected):
                voice.playback_controls(Event(), stop, halt)
            self.assertTrue(stop.is_set())
            self.assertEqual(halt.call_count, int(expected == "emergency"))

    def test_stale_stop_ignored(self):
        done, stop, halt = Event(), Event(), Mock()

        def stale(*args, **kwargs):
            done.set()
            return "emergency"

        with patch.object(voice, "wake", side_effect=stale):
            voice.playback_controls(done, stop, halt)
        halt.assert_not_called()
        self.assertFalse(stop.is_set())
