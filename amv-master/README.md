# amv-master

A Claude Code skill and a small engine for editing AMVs to a full song. The edit is a Python list of shots (the "ledger"); the same list renders as a 720p preview, 1080p60 or 4K60.

## Showcase

| Montagem Elder x Jane Doe | Tralala x Nilou | Funk Mandala x Kafka |
|---|---|---|
| [![Montagem Elder x Jane Doe](https://i.ytimg.com/vi/swxoGfHrYZ8/maxresdefault.jpg)](https://www.youtube.com/watch?v=swxoGfHrYZ8) | [![Tralala x Nilou](https://i.ytimg.com/vi/x8z0mAEnhcY/maxresdefault.jpg)](https://www.youtube.com/watch?v=x8z0mAEnhcY) | [![Funk Mandala x Kafka](https://i.ytimg.com/vi/qy4It71yS5w/maxresdefault.jpg)](https://www.youtube.com/watch?v=qy4It71yS5w) |

Click to watch. More edits: [@raravislowed](https://www.youtube.com/@raravislowed)

## Contents

- `SKILL.md`: workflow, pacing, transitions, checks
- `scripts/amv.py`: engine (lint, retime, interpolation, upscale, camera, beat effects, transitions, encode)
- `scripts/beats.py`: onset table and tempo grid; `python beats.py` needs a WAV path
- `scripts/verify.py`, `dense.py`, `part_check.py`: contact sheets and checks around every cut

No footage or music is included; `examples/demo.py` generates its own test material. Use material you have the right to use.

## Quick start

Windows, an NVIDIA GPU with 12 GB, `ffmpeg` on PATH, Python 3.10+.

```
pip install torch --index-url https://download.pytorch.org/whl/cu128
pip install -r requirements.txt
python examples/demo.py          # 720p preview, no models needed
python get_models.py             # about 250 MB, needs git
python examples/demo.py --full   # 1080p60 with RIFE, Real-ESRGAN and BiRefNet
```

The demo edits generated test footage, so you can check the setup before using your own clips. Output goes to `examples/out/`.

## Requirements

- Windows (the load and memory guards call Win32)
- NVIDIA GPU: rendering uses CUDA and NVENC (`h264_nvenc`, `hevc_nvenc`), `nvidia-smi` for the temperature guard
- Tested on one card only (RTX 3080 Ti, 12 GB). The matte model alone needs about 6 GB.

`gentle()` pins the process to CPU mask `0x3F` (6 logical CPUs); change `cores=` for your machine. `part_check.py` assumes 60 fps.

## Third-party models

Not included; `get_models.py` downloads them from their authors.

| Model | Source | Licence |
|---|---|---|
| RIFE 4.26 (frame interpolation) | [vs-rife](https://github.com/HolyWu/vs-rife), [Practical-RIFE](https://github.com/hzwer/Practical-RIFE) | MIT |
| Real-ESRGAN animevideov3 (upscaling) | [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) | BSD-3-Clause |
| BiRefNet general lite (subject mask) | [BiRefNet](https://github.com/ZhengPeng7/BiRefNet), ONNX file from [rembg](https://github.com/danielgatis/rembg) | MIT |

## Licence

MIT for the code in this repository (see `LICENSE`). Footage and music you edit with it keep their own rights.
