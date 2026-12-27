from __future__ import annotations

import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


class OllamaProvisionError(RuntimeError):
    pass


def find_ollama() -> str | None:
    return shutil.which("ollama")


def start_ollama(url: str = "http://127.0.0.1:11434") -> None:
    executable = find_ollama()
    if not executable:
        raise OllamaProvisionError(
            "Ollama is not installed. Download it from https://ollama.com/download "
            "and launch Golden Age of Studios again."
        )
    try:
        subprocess.Popen(
            [executable, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise OllamaProvisionError(f"Could not start Ollama: {error}") from error
