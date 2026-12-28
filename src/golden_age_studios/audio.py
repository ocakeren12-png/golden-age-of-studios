from __future__ import annotations

import hashlib
import base64
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .media import MediaError, find_executable


class AudioError(RuntimeError):
    pass


def synthesize_dialogue(
    character: str,
    line: str,
    output_path: Path,
    *,
    voice: str = "en",
    words_per_minute: int = 150,
) -> Path:
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak:
        bundled_root = getattr(sys, "_MEIPASS", "")
        if bundled_root:
            root = Path(bundled_root)
            for name in (
                "espeak-ng",
                "espeak",
                "espeak-ng.exe",
                "espeak.exe",
            ):
                candidate = root / name
                if candidate.is_file():
                    espeak = str(candidate)
                    break
    if not character.strip() or not line.strip():
        raise AudioError("Dialogue requires a character and line.")
    if not 80 <= words_per_minute <= 220:
        raise AudioError("Dialogue speech speed must be between 80 and 220 words per minute.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not espeak:
        _synthesize_native_dialogue(character, line, output_path, words_per_minute)
        return output_path

    digest = hashlib.sha256(character.strip().lower().encode("utf-8")).digest()
    pitch = 35 + (digest[0] % 41)
    amplitude = 145 + (digest[1] % 31)
    command = [
        espeak,
        "-v",
        voice,
        "-s",
        str(words_per_minute),
        "-p",
        str(pitch),
        "-a",
        str(amplitude),
        "-w",
        str(output_path),
        line,
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or "The speech engine could not synthesize dialogue"
        raise AudioError(detail) from error
    if not output_path.is_file():
        raise AudioError("The speech engine produced no audio file.")
    return output_path


def _synthesize_native_dialogue(
    character: str,
    line: str,
    output_path: Path,
    words_per_minute: int,
) -> None:
    system = platform.system()
    if system == "Windows":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if not powershell:
            raise AudioError("Windows PowerShell speech synthesis is unavailable.")
        escaped_text = line.replace("'", "''")
        escaped_path = str(output_path.resolve()).replace("'", "''")
        script = (
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {max(-5, min(5, round((words_per_minute - 150) / 20)))}; "
            f"$s.SetOutputToWaveFile('{escaped_path}'); "
            f"$s.Speak('{escaped_text}'); $s.Dispose()"
        )
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        try:
            subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise AudioError("Windows speech synthesis failed.") from error
    elif system == "Darwin":
        say = shutil.which("say")
        try:
            ffmpeg = find_executable("ffmpeg")
        except MediaError:
            ffmpeg = None
        if not say or not ffmpeg:
            raise AudioError("macOS speech synthesis or FFmpeg is unavailable.")
        with tempfile.NamedTemporaryFile(suffix=".aiff", delete=False) as temporary:
            aiff_path = Path(temporary.name)
        try:
            subprocess.run(
                [say, "-r", str(words_per_minute), "-o", str(aiff_path), line],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
            subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error", "-i", str(aiff_path),
                    "-c:a", "pcm_s16le", str(output_path),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise AudioError("macOS speech synthesis failed.") from error
        finally:
            aiff_path.unlink(missing_ok=True)
    else:
        raise AudioError(
            f"No dialogue synthesis engine is available on {system}."
        )
    if not output_path.is_file() or output_path.stat().st_size <= 44:
        raise AudioError("The system speech engine returned no usable audio.")
