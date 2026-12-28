from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LicensedTrack:
    track_id: str
    name: str
    category: str
    license: str
    attribution: str
    description: str
    frequencies: tuple[float, ...]


CURATED_TRACKS = (
    LicensedTrack("ga-emotional-01", "Emberlight", "emotional", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Warm emotional piano-like ambience", (220.0, 277.18, 329.63)),
    LicensedTrack("ga-suspense-01", "Low Signal", "suspense", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Tension-building low pulse", (55.0, 82.41, 110.0)),
    LicensedTrack("ga-action-01", "Velocity", "action", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Energetic cinematic pulse", (65.41, 98.0, 130.81)),
    LicensedTrack("ga-horror-01", "Night Chamber", "horror", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Dark horror ambience", (43.65, 73.42, 87.31)),
    LicensedTrack("ga-scifi-01", "Orbital Blue", "science-fiction", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Science-fiction atmosphere", (110.0, 164.81, 246.94)),
    LicensedTrack("ga-dramatic-01", "Final Horizon", "dramatic", "CC0-1.0", "Golden Age Interactive (original synthesis)", "Dramatic orchestral-style bed", (146.83, 220.0, 293.66)),
)


def select_track(scene_description: str, location: str = "") -> LicensedTrack:
    text = f"{scene_description} {location}".lower()
    categories = (
        ("horror", ("horror", "night", "ghost", "haunted")),
        ("action", ("fight", "battle", "chase", "action", "explosion")),
        ("suspense", ("secret", "suspense", "tension", "mystery", "signal")),
        ("science-fiction", ("space", "alien", "robot", "future", "science-fiction")),
        ("emotional", ("love", "memory", "family", "tears", "emotional")),
        ("dramatic", ("court", "final", "drama", "choice", "destiny")),
    )
    selected = "dramatic"
    for category, words in categories:
        if any(word in text for word in words):
            selected = category
            break
    return next(track for track in CURATED_TRACKS if track.category == selected)


def generate_cc0_track(track: LicensedTrack, duration: float, output_path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is not available for music synthesis.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sine_inputs = []
    for frequency in track.frequencies:
        sine_inputs.extend([
            "-f", "lavfi",
            "-i", f"sine=frequency={frequency:.2f}:sample_rate=48000:duration={duration:.3f}",
        ])
    filter_parts = []
    for index in range(len(track.frequencies)):
        filter_parts.append(f"[{index}:a]")
    mix = (
        "".join(filter_parts)
        + f"amix=inputs={len(track.frequencies)}:duration=longest:"
        "normalize=0,volume=0.10,"
        f"afade=t=in:d=2,afade=t=out:st={max(0, duration - 3):.3f}:d=3,"
        "highpass=f=40,lowpass=f=5000[audio]"
    )
    command = [
        ffmpeg, "-y", "-v", "error",
        *sine_inputs,
        "-filter_complex", mix,
        "-map", "[audio]",
        "-t", f"{duration:.3f}",
        "-c:a", "aac",
        "-b:a", "192k",
        str(output_path),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)
    if not output_path.is_file():
        raise RuntimeError("Music synthesis returned no file.")
    return output_path
