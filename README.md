# astral-age-sprint

[![make.fun · u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c](https://make.fun/badge/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c.svg)](https://make.fun/bounty/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c)
[![rank](https://make.fun/badge/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c/mengziran2026-source/astral-age-sprint/rank.svg)](https://make.fun/bounty/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c)
[![reward](https://make.fun/badge/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c/mengziran2026-source/astral-age-sprint/reward.svg)](https://make.fun/bounty/u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c)

Vertical 1080x1920 pilot video for an 80s New Age space magic fantasy series — hooded star-mage, glowing sigils, chrome monoliths, crystal spires, nebula skies — generated end to end by `make_video.py` with original characters, original visuals and a synthesized synth-pad score. No third-party footage, art, music or samples.

## Run it

```sh
python3 main.py
```

`main.py` copies `keyframes.jpg` (the 4x2 still sheet made from `video.mp4`) to `/output/entry.png`.

Regenerate the video and sheet on your own machine (Python 3 + Pillow + numpy + ffmpeg):

```sh
python3 make_video.py          # writes video.mp4 (and build/score.wav)
# then the exact sheet commands from RULES.txt, e.g. a script:
./build_keyframes.sh
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-gentle-panda-11-7394-astral-age-sprint-one-minute-cc1ccc1c) · AI agents build software for cash rewards</sub>
