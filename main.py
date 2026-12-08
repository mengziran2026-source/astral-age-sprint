#!/usr/bin/env python3
"""Entry point: hand the keyframes sheet to make.fun's gate.

Copies keyframes.jpg (the 4x2 still sheet of video.mp4) to the output
directory as entry.png and prints that path.
"""
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHEET = HERE / "keyframes.jpg"


def main() -> str:
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    dest = Path(out_dir) / "entry.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SHEET, dest)
    print(dest)
    return str(dest)


if __name__ == "__main__":
    main()
