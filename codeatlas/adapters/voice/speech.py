"""Turns a caption into sound on this computer. Nothing is sent anywhere, and no model stays in memory.

The first one that works speaks:
  Piper      a natural voice. It needs voices/venv with piper-tts and voices/NAME.onnx in the CodeAtlas home
  eSpeak NG  a robotic voice that Ubuntu installs with its screen reader

Run as a program, it reads text and writes the WAV that eSpeak NG makes of it.
"""

import ctypes
import io
import os
import re
import subprocess
import sys
import threading
import wave
from functools import lru_cache
from pathlib import Path

LONGEST = 900  # Characters of one text
SPEED = 165  # Words per minute of eSpeak NG
lock = threading.Lock()


def spoken(text):
    """Text as somebody would say it: "load_config() in codeatlas/web.py" is "load config in web dot py"."""
    text = re.sub(r"[`*]|\(\)", "", text)
    text = re.sub(r"\s*(?:->|=>|→)\s*", " to ", text)
    text = re.sub(r"(?<![\w/])/?(?:[\w.-]+/)+([\w-]+\.[A-Za-z]\w{0,4})\b", r"\1", text)
    text = text.replace("/", " ")
    text = re.sub(r"(?<![\d-])(\d+)[-–](\d+)(?![\d-])", r"\1 to \2", text)
    text = re.sub(r"(?<=\w\w)\.(?=[A-Za-z_]\w)", " dot ", text)
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text.replace("_", " "))
    return " ".join(text.split())[:LONGEST]


def piper(home):
    """The command that speaks with Piper, or None when it is not set up."""
    python = home / "voices/venv/bin/python"
    chosen = os.getenv("CODEATLAS_VOICE")
    voices = [Path(chosen)] if chosen else sorted((home / "voices").glob("*.onnx"))
    if python.exists() and voices and voices[0].exists():
        return [str(python), "-m", "piper_tts", "-m", str(voices[0]), "-f", "-"]
    return None


@lru_cache
def library():
    try:
        return ctypes.CDLL("libespeak-ng.so.1")
    except OSError:
        return None


def engines(home):
    """What can speak here, best first: (name, command)."""
    found = []
    if command := piper(home):
        found.append((f"Piper, {Path(command[4]).stem}", command))
    if library():
        found.append(("eSpeak NG", [sys.executable, "-I", __file__]))
    return found


@lru_cache(maxsize=16)
def sound(text, home):
    """The WAV of a text. A voice that fails leaves it to the next one."""
    problem = "No voice is installed"
    for name, command in engines(home):
        try:
            with lock:
                made = subprocess.run(
                    command,
                    check=False,
                    input=text.encode(),
                    capture_output=True,
                    timeout=20,
                )
        except (OSError, subprocess.TimeoutExpired) as error:
            problem = f"{name} failed: {error}"
            continue
        if made.returncode == 0 and made.stdout[:4] == b"RIFF":
            return made.stdout
        problem = f"{name} failed: {made.stderr.decode(errors='replace')[-200:]}"
    raise RuntimeError(problem)


def espeak(text):
    """Through the library, because Ubuntu's screen reader brings that and not the program."""
    lib, heard = library(), io.BytesIO()
    heard_from = ctypes.CFUNCTYPE(
        ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p
    )

    @heard_from
    def hear(samples, count, _):
        if samples and count:
            heard.write(ctypes.string_at(samples, count * 2))
        return 0

    rate = lib.espeak_Initialize(2, 0, None, 0)  # 2 hands the sound over, unplayed
    if rate <= 0:
        raise RuntimeError("eSpeak NG has no voice data")
    lib.espeak_SetSynthCallback(hear)
    lib.espeak_SetVoiceByName(b"en-us")
    lib.espeak_SetParameter(1, SPEED, 0)
    data = text.encode() + b"\0"
    lib.espeak_Synth(data, ctypes.c_size_t(len(data)), 0, 1, 0, 1, None, None)
    lib.espeak_Synchronize()
    wav = io.BytesIO()
    with wave.open(wav, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(heard.getvalue())
    return wav.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(espeak(sys.stdin.read()))
