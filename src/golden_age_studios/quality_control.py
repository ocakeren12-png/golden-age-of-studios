from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .media import MediaError, find_executable, probe_media


@dataclass(frozen=True)
class QualityReport:
    path: str
    duration: float
    width: int
    height: int
    frame_rate: float
    issues: tuple[str, ...]


def analyze_media(path: Path, requested_duration: float, width: int, height: int, frame_rate: float) -> QualityReport:
    info = probe_media(path)
    issues = []
    if not info.has_video:
        issues.append("Missing video stream")
    if not info.has_audio:
        issues.append("Missing audio stream")
    if abs(info.duration - requested_duration) > 0.10:
        issues.append(
            f"Runtime mismatch: {info.duration:.3f}s actual, {requested_duration:.3f}s expected"
        )
    if info.width != width or info.height != height:
        issues.append(f"Resolution mismatch: {info.width}x{info.height}")
    if abs(info.frame_rate - frame_rate) > 0.10:
        issues.append(f"Frame-rate mismatch: {info.frame_rate:.3f} fps")

    try:
        ffmpeg = find_executable("ffmpeg")
    except MediaError:
        ffmpeg = None
    if ffmpeg:
        try:
            result = subprocess.run(
                [
                    ffmpeg, "-v", "info", "-i", str(path),
                    "-vf", "blackdetect=d=1:pix_th=0.10",
                    "-an", "-f", "null", "-",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            output = result.stderr.lower()
            if "black_start" in output:
                issues.append("Black frames detected")
        except subprocess.CalledProcessError:
            issues.append("Media analysis command failed")

        try:
            result = subprocess.run(
                [
                    ffmpeg, "-v", "info", "-i", str(path),
                    "-af", "silencedetect=n=-50dB:d=3",
                    "-vn", "-f", "null", "-",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            if "silence_start" in result.stderr.lower():
                issues.append("Unwanted extended silence detected")
        except subprocess.CalledProcessError:
            issues.append("Audio analysis command failed")

    return QualityReport(
        path=str(path),
        duration=info.duration,
        width=info.width,
        height=info.height,
        frame_rate=info.frame_rate,
        issues=tuple(issues),
    )
