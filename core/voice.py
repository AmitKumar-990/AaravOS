"""Push-to-talk via native Windows wave input. No persistent recordings."""

import ctypes
import io
import json
import math
import struct
import time
import wave
from threading import Event
from collections.abc import Callable
import httpx


def wake_result(raw: bytes, controls_only: bool = False) -> bool | str:
    """Never dispatch dictation from the playback control listener."""
    phrase = raw.decode("utf-8", errors="replace").strip().rstrip("?!.,")
    key = " ".join(phrase.casefold().split())
    if key in ("aarav emergency stop", "hey aarav emergency stop"):
        return "emergency"
    if key in ("aarav stop speaking", "hey aarav stop speaking"):
        return "interrupt"
    if controls_only:
        return False
    if key in ("aarav", "hey aarav"):
        return True
    if key.startswith(("aarav ", "hey aarav ")):
        return phrase[:512]
    return False


def wake(stop: Event, controls_only: bool = False) -> bool | str:
    import subprocess
    import win32api
    from pathlib import Path

    script = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$controlsOnly=__CONTROLS__
Add-Type -AssemblyName System.Speech
$engine=[System.Speech.Recognition.SpeechRecognitionEngine]::new([Globalization.CultureInfo]::GetCultureInfo('en-US'))
try {
  $words=@('Aarav emergency stop','Hey Aarav emergency stop','Aarav stop speaking','Hey Aarav stop speaking')
  if(-not $controlsOnly){$words+=@('Aarav','Hey Aarav')}
  $choices=[System.Speech.Recognition.Choices]::new([string[]]$words)
  $grammar=[System.Speech.Recognition.GrammarBuilder]::new($choices)
  $grammar.Culture=$engine.RecognizerInfo.Culture
  $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($grammar))
  if(-not $controlsOnly){
  foreach($name in @("Aarav","Hey Aarav")){
  $prefix=[System.Speech.Recognition.GrammarBuilder]::new()
  $prefix.Culture=$engine.RecognizerInfo.Culture
  $prefix.Append($name)
  $prefix.AppendDictation()
  $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($prefix))
  }
  }
  $engine.SetInputToDefaultAudioDevice()
  $end=[DateTime]::UtcNow.AddSeconds(60)
  while([DateTime]::UtcNow -lt $end){
    $result=$engine.Recognize([TimeSpan]::FromSeconds(3))
    if($result -and $result.Confidence -ge 0.78){Write-Output $result.Text; break}
  }
} finally { $engine.Dispose() }
"""
    script = script.replace("__CONTROLS__", "$true" if controls_only else "$false")
    binary = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
    if stop.is_set():
        return False
    with subprocess.Popen(
        [str(binary), "-NoProfile", "-NonInteractive", "-Command", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        until = time.monotonic() + 75
        while proc.poll() is None:
            if stop.wait(0.1) or time.monotonic() > until:
                proc.kill()
                return False
        if proc.returncode:
            raise OSError("Windows speech recognition unavailable")
        return wake_result(proc.communicate()[0], controls_only)


def playback_controls(done: Event, stop: Event, halt: Callable[[], None]) -> None:
    """Listen locally for cancellation only. Never forward audio or commands."""
    while not done.is_set() and not stop.is_set():
        result = wake(done, controls_only=True)
        if done.is_set() or stop.is_set():
            return
        if result == "emergency":
            stop.set()
            halt()
            return
        if result == "interrupt":
            stop.set()
            return


class Header(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_uint32),
        ("used", ctypes.c_uint32),
        ("user", ctypes.c_size_t),
        ("flags", ctypes.c_uint32),
        ("loops", ctypes.c_uint32),
        ("next", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


def level(pcm: bytes) -> float:
    samples = memoryview(pcm).cast("h")
    return min(1.0, math.sqrt(sum(x * x for x in samples) / max(1, len(samples))) / 6000)


def wav(pcm: bytes) -> bytes:
    if not 3200 <= len(pcm) <= 960000 or len(pcm) % 2:
        raise ValueError("Record 0.1–30 seconds")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", ""))
        writer.writeframes(pcm)
    return buf.getvalue()


def inputs() -> dict[int, str]:
    """Enumerate Windows wave devices without opening a recording stream."""

    class Caps(ctypes.Structure):
        _fields_ = [
            ("vendor", ctypes.c_uint16),
            ("product", ctypes.c_uint16),
            ("version", ctypes.c_uint32),
            ("name", ctypes.c_wchar * 32),
            ("formats", ctypes.c_uint32),
            ("channels", ctypes.c_uint16),
            ("reserved", ctypes.c_uint16),
        ]

    api = ctypes.WinDLL("winmm")
    devices = {-1: "Windows default"}
    for i in range(min(api.waveInGetNumDevs(), 64)):
        caps = Caps()
        if not api.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)):
            devices[i] = f"{i} - {caps.name}"
    return devices


def installed_voices() -> list[str]:
    import winreg

    names = ["Windows default"]
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Speech\Voices\Tokens"
        ) as base:
            for i in range(winreg.QueryInfoKey(base)[0]):
                with winreg.OpenKey(base, winreg.EnumKey(base, i)) as key:
                    names.append(winreg.QueryValueEx(key, "")[0])
    except OSError:
        pass
    return names


def capture_block(data: bytearray, block: bytes, started: bool) -> bool:
    """Keep 400 ms of pre-roll so a late command reaches Windows dictation."""
    audible = level(block) > 0.055
    data.extend(block)
    if not started and not audible:
        del data[:-12800]
    return audible


def record(
    end: Event, meter: Callable[[float], None], device: int = -1, duration: float = 30
) -> bytes:
    api = ctypes.WinDLL("winmm")
    handle = ctypes.c_void_p()
    fmt = ctypes.create_string_buffer(struct.pack("<HHIIHHH", 1, 1, 16000, 32000, 2, 16, 0))

    def check(code: int):
        if code:
            raise OSError("Windows microphone error " + str(code))

    check(api.waveInOpen(ctypes.byref(handle), device, fmt, 0, 0, 0))
    data = bytearray()
    buffers = [ctypes.create_string_buffer(3200) for _ in range(4)]
    headers = []
    length = ctypes.sizeof(Header)
    try:
        for buffer in buffers:
            h = Header(ctypes.addressof(buffer), len(buffer))
            check(api.waveInPrepareHeader(handle, ctypes.byref(h), length))
            headers.append(h)
            check(api.waveInAddBuffer(handle, ctypes.byref(h), length))
        check(api.waveInStart(handle))
        start = time.monotonic()
        last_sound = 0.0
        index = 0
        while (
            not end.wait(0.01)
            and time.monotonic() - start < min(30, duration)
            and len(data) < 960000
        ):
            h = headers[index]
            if h.flags & 1:
                block = buffers[index].raw[: h.used]
                meter(level(block))
                if capture_block(data, block, bool(last_sound)):
                    last_sound = time.monotonic()
                elif last_sound and time.monotonic() - last_sound > 1.1:
                    break
                check(api.waveInAddBuffer(handle, ctypes.byref(h), length))
                index = (index + 1) % 4
    finally:
        api.waveInReset(handle)
        for h in headers:
            api.waveInUnprepareHeader(handle, ctypes.byref(h), length)
        api.waveInClose(handle)
    return wav(bytes(data)) if last_sound and len(data) >= 6400 else b""


def windows_transcript(audio: bytes, stop: Event) -> str:
    """One utterance via installed Windows dictation. No audio file or remote fallback."""
    import subprocess
    from pathlib import Path
    import win32api

    if stop.is_set():
        raise InterruptedError
    if not audio.startswith(b"RIFF") or len(audio) > 1000000:
        raise ValueError("Invalid Windows voice recording")
    script = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$memory=[IO.MemoryStream]::new()
$engine=[System.Speech.Recognition.SpeechRecognitionEngine]::new([Globalization.CultureInfo]::GetCultureInfo('en-US'))
try {
 [Console]::OpenStandardInput().CopyTo($memory)
 $memory.Position=0
 $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
 $commands=[System.Speech.Recognition.Choices]::new([string[]]@(
   "who are you","what is my name","open calculator","open notepad",
   "open VS Code","stop listening","emergency stop","what time is it"))
 $builder=[System.Speech.Recognition.GrammarBuilder]::new($commands)
 $builder.Culture=$engine.RecognizerInfo.Culture
 $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($builder))
 $engine.SetInputToWaveStream($memory)
 $result=$engine.Recognize([TimeSpan]::FromSeconds(10))
 if($result -and $result.Confidence -ge 0.35){
   [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
   [Console]::Write($result.Text)
 }
} finally { $engine.Dispose(); $memory.Dispose() }
"""
    binary = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
    with subprocess.Popen(
        [str(binary), "-NoProfile", "-NonInteractive", "-Command", script],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        deadline = time.monotonic() + 20
        data: bytes | None = audio
        while True:
            if stop.is_set() or time.monotonic() > deadline:
                proc.kill()
                proc.communicate()
                if stop.is_set():
                    raise InterruptedError
                raise TimeoutError
            try:
                out, _ = proc.communicate(data, timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                data = None
        if proc.returncode:
            raise ValueError("Windows English speech recognition unavailable")
        text = out.decode("utf8").strip()
        if not text or len(text) > 2000:
            raise ValueError("No clear speech detected. Try a shorter English phrase.")
        return text


def transcribe(
    audio: bytes,
    key: str,
    language: str,
    transport: httpx.BaseTransport | None = None,
    *,
    stop: Event | None = None,
) -> str:
    if stop and stop.is_set():
        raise InterruptedError
    if not key or language not in ("en", "hi", "auto") or not 0 < len(audio) <= 1000000:
        raise ValueError("Invalid voice request")
    data = {"model": "whisper-large-v3-turbo"}
    if language != "auto":
        data["language"] = language
    with httpx.Client(timeout=25, trust_env=False, transport=transport) as client:
        deadline = time.monotonic() + 25
        with client.stream(
            "POST",
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": "Bearer " + key},
            data=data,
            files={
                "file": ("voice.ogg", audio, "audio/ogg")
                if audio.startswith(b"OggS")
                else ("voice.wav", audio, "audio/wav")
            },
        ) as r:
            r.raise_for_status()
            body = bytearray()
            for chunk in r.iter_bytes(chunk_size=4096):
                if stop and stop.is_set():
                    raise InterruptedError
                if len(body) + len(chunk) > 64000 or time.monotonic() > deadline:
                    raise ValueError("Transcription response budget exceeded")
                body.extend(chunk)
        if stop and stop.is_set():
            raise InterruptedError
        text = json.loads(body)["text"]
        if type(text) is not str or not 0 < len(text.strip()) <= 8000:
            raise ValueError("Empty transcript")
        return text.strip()


def spoken_attachment(text: str, stop: Event) -> bytes:
    """Render plain text through Windows SAPI into a bounded in-memory WAV."""
    import pythoncom
    from win32com.client import Dispatch

    if stop.is_set():
        raise InterruptedError
    if not text.strip() or len(text) > 280 or "\x00" in text:
        raise ValueError("Choose a short reply")
    pythoncom.CoInitialize()
    try:
        stream = Dispatch("SAPI.SpMemoryStream")
        stream.Format.Type = 18
        speaker = Dispatch("SAPI.SpVoice")
        speaker.AllowAudioOutputFormatChangesOnNextSet = False
        speaker.AudioOutputStream = stream
        speaker.Speak(text, 1 | 16)
        until = time.monotonic() + 15
        while not speaker.WaitUntilDone(50):
            if stop.is_set() or time.monotonic() > until:
                speaker.Speak("", 3 | 16)
                raise InterruptedError
        if stop.is_set():
            raise InterruptedError
        if stream.Format.Type != 18:
            raise ValueError("Unsupported speech format")
        return wav(bytes(stream.GetData()))
    finally:
        pythoncom.CoUninitialize()


def recognize(audio: bytes, key: str, language: str, stop: Event) -> str:
    if stop.is_set():
        raise InterruptedError
    if key and language != "windows":
        try:
            return transcribe(audio, key, language, stop=stop)
        except (httpx.HTTPError, ValueError, KeyError, TimeoutError):
            if stop.is_set():
                raise InterruptedError
    return windows_transcript(audio, stop)


def neural_pcm(
    text: str, key: str, voice_id: str, stop: Event, transport: httpx.BaseTransport | None = None
) -> bytes:
    import re

    if not key or not re.fullmatch(r"[A-Za-z0-9]{12,48}", voice_id) or not 0 < len(text) <= 550:
        raise ValueError("Check free voice configuration")
    if stop.is_set():
        raise InterruptedError
    data = bytearray()
    until = time.monotonic() + 12
    with (
        httpx.Client(timeout=6, transport=transport, trust_env=False) as client,
        client.stream(
            "POST",
            "https://api.elevenlabs.io/v1/text-to-speech/" + voice_id,
            params={"output_format": "pcm_16000"},
            headers={"xi-api-key": key},
            json={"text": text, "model_id": "eleven_multilingual_v2"},
        ) as response,
    ):
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith(
            ("audio/pcm", "application/octet-stream")
        ):
            raise ValueError("Unexpected speech format")
        for block in response.iter_bytes():
            if stop.is_set():
                raise InterruptedError
            if time.monotonic() > until or len(data) + len(block) > 1920000:
                raise ValueError("Speech budget exceeded")
            data.extend(block)
    if not data or len(data) % 2:
        raise ValueError("Incomplete speech")
    return bytes(data)


def speak(
    text: str, stop: Event, rate: int, volume: int = 85, name: str = "", pcm: bytes = b""
) -> None:
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        speaker = Dispatch("SAPI.SpVoice")
        if stop.is_set():
            return
        if name and name != "Windows default":
            for token in speaker.GetVoices():
                if token.GetDescription() == name:
                    speaker.Voice = token
                    break
        speaker.Volume = max(0, min(100, volume))
        speaker.Rate = max(-5, min(5, rate))
        if pcm:
            stream = Dispatch("SAPI.SpMemoryStream")
            stream.Format.Type = 18
            stream.SetData(pcm)
            speaker.SpeakStream(stream, 1)
        else:
            speaker.Speak(text[:4000], 1 | 16)
        while not speaker.WaitUntilDone(80):
            if stop.is_set():
                speaker.Speak("", 3 | 16)
                break
    finally:
        pythoncom.CoUninitialize()
