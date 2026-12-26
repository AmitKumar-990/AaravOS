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

    def test_late_command_keeps_only_short_preroll(self):
        data = bytearray()
        quiet = bytes(3200)
        speech = b"\x00\x10" * 1600
        for _ in range(180):
            self.assertFalse(voice.capture_block(data, quiet, False))
        self.assertEqual(len(data), 12800)
        self.assertTrue(voice.capture_block(data, speech, False))
        for _ in range(8):
            voice.capture_block(data, quiet, True)
        self.assertEqual(data, quiet * 4 + speech + quiet * 8)

    def test_wake_and_command(self):
        self.assertIs(voice.wake_result(b"Hey Aarav"), True)
        self.assertEqual(voice.wake_result(b"Hey Aarav open Calculator"),
                         "Hey Aarav open Calculator")
        self.assertFalse(voice.wake_result(b"open Calculator"))
