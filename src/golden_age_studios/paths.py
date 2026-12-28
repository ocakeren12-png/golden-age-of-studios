from __future__ import annotations

import os
import platform
from pathlib import Path


APPLICATION_DIRECTORY = "golden-age-of-studios"


def user_data_directory() -> Path:
    system = platform.system()
    if system == "Windows":
        root = Path(
            os.environ.get(
                "LOCALAPPDATA",
                Path.home() / "AppData" / "Local",
            )
        )
    elif system == "Darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return root / APPLICATION_DIRECTORY


def user_config_directory() -> Path:
    system = platform.system()
    if system == "Windows":
        root = Path(
            os.environ.get(
                "APPDATA",
                Path.home() / "AppData" / "Roaming",
            )
        )
    elif system == "Darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return root / APPLICATION_DIRECTORY
