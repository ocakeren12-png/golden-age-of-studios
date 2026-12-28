from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import tempfile
from typing import Callable
from pathlib import Path
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class OllamaError(RuntimeError):
    pass


@dataclass(frozen=True)
class HardwareProfile:
    system: str
    machine: str
    cpu_count: int
    memory_bytes: int
    accelerated: bool


@dataclass(frozen=True)
class OllamaModel:
    name: str
    description: str
    download_gb: float
    minimum_ram_gb: int
    recommended_ram_gb: int


CURATED_MODELS = (
    OllamaModel("qwen3:8b", "Balanced planning and screenplay understanding", 5.2, 8, 16),
    OllamaModel("llama3.2:3b", "Fast, lightweight production planning", 2.0, 4, 8),
    OllamaModel("deepseek-r1:8b", "Detailed reasoning for continuity and scene structure", 5.1, 8, 16),
)


def detect_hardware() -> HardwareProfile:
    memory = 0
    if platform.system() == "Linux":
        try:
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal"):
                    memory = int(line.split()[1]) * 1024
                    break
        except OSError:
            pass
    if not memory:
        try:
            import psutil
            memory = psutil.virtual_memory().total
        except (ImportError, AttributeError):
            memory = 8 * 1024 ** 3
    accelerated = any(
        shutil.which(command)
        for command in ("nvidia-smi", "rocm-smi", "metal")
    )
    return HardwareProfile(
        platform.system(),
        platform.machine(),
        os.cpu_count() or 1,
        memory,
        accelerated,
    )


class OllamaClient:
    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: float = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def list_models(self) -> list[str]:
        payload = self._request("GET", "/api/tags")
        models = payload.get("models")
        if not isinstance(models, list):
            raise OllamaError("Ollama returned an invalid model list.")
        return [
            model["name"]
            for model in models
            if isinstance(model, dict) and isinstance(model.get("name"), str)
        ]

    def chat_json(self, model: str, prompt: str) -> dict:
        if not model.strip():
            raise OllamaError("Choose an installed Ollama model in Settings.")
        payload = self._request(
            "POST",
            "/api/chat",
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
            },
        )
        try:
            content = payload["message"]["content"]
            result = json.loads(content)
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise OllamaError("Ollama did not return valid JSON planning output.") from error
        if not isinstance(result, dict):
            raise OllamaError("Ollama planning output must be a JSON object.")
        return result

    def pull_model(
        self,
        model: str,
        on_progress: Callable[[dict], None] | None = None,
    ) -> None:
        """Stream Ollama's native pull API and fail clearly on interruption."""
        payload = self._stream_request(
            "/api/pull",
            {"name": model, "stream": True},
            on_progress=on_progress,
        )
        if not payload:
            raise OllamaError("Ollama returned no model download status.")
        if payload[-1].get("status") not in ("success",):
            status = payload[-1].get("status", "unknown")
            raise OllamaError(f"Model download ended without success: {status}")

    def is_installed(self, model: str) -> bool:
        return model in self.list_models()

    def _stream_request(
        self,
        route: str,
        body: dict,
        on_progress: Callable[[dict], None] | None = None,
    ) -> list[dict]:
        data = json.dumps(body).encode("utf-8")
        request = Request(
            f"{self.base_url}{route}",
            data=data,
            method="POST",
            headers={"Accept": "application/x-ndjson", "Content-Type": "application/json"},
        )
        responses = []
        try:
            with urlopen(request, timeout=600) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    if not isinstance(item, dict):
                        raise OllamaError("Ollama returned an invalid model download response.")
                    if item.get("error"):
                        raise OllamaError(str(item["error"]))
                    responses.append(item)
                    if on_progress:
                        on_progress(item)
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise OllamaError(f"Ollama returned HTTP {error.code}: {detail}") from error
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise OllamaError("Ollama model download was interrupted or could not start.") from error
        return responses

    def _request(self, method: str, route: str, body: dict | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(
            f"{self.base_url}{route}",
            data=data,
            method=method,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise OllamaError(f"Ollama returned HTTP {error.code}: {detail}") from error
        except (URLError, TimeoutError, OSError) as error:
            raise OllamaError(
                f"Could not connect to Ollama at {self.base_url}. Start Ollama and retry."
            ) from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise OllamaError("Ollama returned an invalid JSON response.") from error
        if not isinstance(result, dict):
            raise OllamaError("Ollama returned an unexpected response.")
        return result
