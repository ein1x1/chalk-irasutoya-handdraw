#!/usr/bin/env python3
"""Check portable runtime dependencies without modifying the environment."""

from __future__ import annotations

import importlib.util
import shutil
import sys


MODULES = {"PIL": "Pillow", "cv2": "opencv-python", "numpy": "numpy"}


def main() -> int:
    missing = [package for module, package in MODULES.items() if importlib.util.find_spec(module) is None]
    for executable in ("ffmpeg", "ffprobe"):
        if shutil.which(executable) is None:
            missing.append(f"{executable} (system executable)")
    if missing:
        print("Missing dependencies: " + ", ".join(missing), file=sys.stderr)
        return 1
    print("Environment ready: Python packages and ffmpeg are available.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
