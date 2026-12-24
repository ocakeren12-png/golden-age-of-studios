from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path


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
        raise AudioError("espeak-ng or espeak is not installed.")
    if not character.strip() or not line.strip():
        raise AudioError("Dialogue requires a character and line.")
    if not 80 <= words_per_minute <= 220:
        raise AudioError("Dialogue speech speed must be between 80 and 220 words per minute.")

    digest = hashlib.sha256(character.strip().lower().encode("utf-8")).digest()
    pitch = 35 + (digest[0] % 41)
    amplitude = 145 + (digest[1] % 31)
    output_path.parent.mkdir(parents=True, exist_ok=True)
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
