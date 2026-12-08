#!/bin/sh
# Build keyframes.jpg from video.mp4 with the exact commands from RULES.txt.
# Run from the repository root (this script's directory).
set -e
cd "$(dirname "$0")"
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 video.mp4)
echo "duration=$D"
for i in 0 1 2 3 4 5 6 7; do
  T=$(awk -v i=$i -v d="$D" 'BEGIN { printf "%.3f", (i + 0.5) * d / 8 }')
  echo "still $i at $T"
  ffmpeg -v error -y -ss "$T" -i video.mp4 -frames:v 1 \
    -vf "scale=248:441:force_original_aspect_ratio=decrease,pad=248:441:(ow-iw)/2:(oh-ih)/2:black" still-$i.png
done
ffmpeg -v error -y -i still-%d.png -vf "tile=4x2:padding=4:color=black" -frames:v 1 -q:v 3 keyframes.jpg
ls -la keyframes.jpg
python3 - <<'PY'
from PIL import Image
import os
im = Image.open("keyframes.jpg")
print("size", im.size, "mode", im.mode, "bytes", os.path.getsize("keyframes.jpg"))
PY
