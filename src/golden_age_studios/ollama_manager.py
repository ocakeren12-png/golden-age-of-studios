from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
import os
import tarfile
import urllib.request
import urllib.error
import platform
from typing import Callable


class OllamaProvisionError(RuntimeError):
    pass


def find_ollama() -> str | None:
    configured = shutil.which("ollama")
    if configured:
        return configured
    destination = support_directory()
    for candidate in (
        destination / ("ollama.exe" if platform.system() == "Windows" else "ollama"),
        destination / "bin" / ("ollama.exe" if platform.system() == "Windows" else "ollama"),
        destination / "ollama" / ("ollama.exe" if platform.system() == "Windows" else "ollama"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def start_ollama(url: str = "http://127.0.0.1:11434", executable: str | None = None) -> None:
    executable = executable or find_ollama()
    if not executable:
        raise OllamaProvisionError(
            "Ollama is not installed. Download it from https://ollama.com/download "
            "and launch Golden Age of Studios again."
        )
    try:
        environment = os.environ.copy()
        executable_path = Path(executable).resolve()
        library_roots = [
            str(executable_path.parent),
            str(executable_path.parent.parent / "lib"),
            str(executable_path.parent.parent / "lib" / "ollama"),
        ]
        existing = environment.get("LD_LIBRARY_PATH", "")
        environment["LD_LIBRARY_PATH"] = ":".join(
            [path for path in library_roots if path] + ([existing] if existing else [])
        )
        environment["OLLAMA_HOST"] = url
        subprocess.Popen(
            [executable, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=environment,
        )
    except OSError as error:
        raise OllamaProvisionError(f"Could not start Ollama: {error}") from error


def support_directory() -> Path:
    if platform.system() == "Windows":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif platform.system() == "Darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    destination = root / "golden-age-of-studios" / "runtime" / "ollama"
    destination.mkdir(parents=True, exist_ok=True)
    return destination


def ensure_ollama(
    on_progress: Callable[[int, int | None], None] | None = None,
) -> str:
    """Install the Ollama runtime automatically when a supported platform is online."""
    configured = find_ollama()
    if configured:
        return configured

    system = platform.system()
    machine = platform.machine().lower()
    destination = support_directory()
    executable_name = "ollama.exe" if system == "Windows" else "ollama"
    executable = destination / executable_name
    if executable.is_file():
        return str(executable)

    if system == "Linux" and machine in ("x86_64", "amd64"):
        url = "https://github.com/ollama/ollama/releases/latest/download/ollama-linux-amd64.tar.zst"
    elif system == "Darwin" and machine in ("arm64", "aarch64"):
        url = "https://github.com/ollama/ollama/releases/latest/download/ollama-darwin.tgz"
    elif system == "Darwin":
        url = "https://github.com/ollama/ollama/releases/latest/download/ollama-darwin.tgz"
    elif system == "Windows":
        url = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"
    else:
        raise OllamaProvisionError(
            f"Automatic Ollama installation is not available for {system}/{machine}."
        )

    archive = destination / (
        "ollama-runtime.zip" if url.endswith(".zip") else "ollama-runtime.archive"
    )
    try:
        _download_archive(url, archive, on_progress)
    except (OSError, urllib.error.URLError) as error:
        raise OllamaProvisionError(
            "Ollama could not be downloaded. Check network access and retry."
        ) from error

    try:
        if url.endswith(".tar.zst"):
            subprocess.run(
                ["tar", "--zstd", "-xf", str(archive), "-C", str(destination)],
                check=True,
            )
            candidate = destination / "bin" / executable_name
            if candidate.is_file():
                executable = candidate
        elif url.endswith(".tgz"):
            with tarfile.open(archive, "r:gz") as bundle:
                bundle.extractall(destination, filter="data")
        elif url.endswith(".zip"):
            import zipfile
            with zipfile.ZipFile(archive) as bundle:
                root = destination.resolve()
                for member in bundle.infolist():
                    target = (destination / member.filename).resolve()
                    if root not in target.parents and target != root:
                        raise OllamaProvisionError("Ollama archive contains an unsafe path.")
                bundle.extractall(destination)
    except (OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
        raise OllamaProvisionError(f"Ollama archive could not be installed: {error}") from error

    for candidate in (
        destination / executable_name,
        destination / "bin" / executable_name,
        destination / "ollama" / executable_name,
    ):
        if candidate.is_file():
            candidate.chmod(candidate.stat().st_mode | 0o111)
            archive.unlink(missing_ok=True)
            return str(candidate)
    raise OllamaProvisionError("Ollama downloaded but its executable was not found.")


def _download_archive(
    url: str,
    archive: Path,
    on_progress: Callable[[int, int | None], None] | None = None,
) -> None:
    partial = archive.with_suffix(archive.suffix + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=1800) as response:
        status = response.getcode()
        append = bool(offset and status == 206)
        if append:
            content_range = response.headers.get("Content-Range", "")
            if not content_range.startswith(f"bytes {offset}-"):
                raise OllamaProvisionError(
                    "Ollama download server returned an invalid resume range."
                )
            total_text = content_range.rsplit("/", 1)[-1]
            total = int(total_text) if total_text.isdigit() else None
        else:
            offset = 0
            total = None
            content_length = response.headers.get("Content-Length")
            if content_length and content_length.isdigit():
                total = int(content_length)
        if total is not None:
            available = shutil.disk_usage(archive.parent).free
            remaining = total - offset
            if remaining > available - 256 * 1024 * 1024:
                raise OllamaProvisionError(
                    "Not enough free disk space to download Ollama safely. "
                    "Free space and retry."
                )

        downloaded = offset
        mode = "ab" if append else "wb"
        with partial.open(mode) as file:
            while chunk := response.read(1024 * 1024):
                file.write(chunk)
                downloaded += len(chunk)
                if on_progress:
                    on_progress(downloaded, total)
            file.flush()
            os.fsync(file.fileno())
    if total is not None and downloaded != total:
        raise OllamaProvisionError(
            "Ollama download was interrupted. Retry to resume it."
        )
    partial.replace(archive)
