# data/

Training data and calibration samples are **not tracked by git**.

## Subdirectories you may have locally

| Path | Content | Tracked |
|---|---|---|
| `data/gesture_data/` | raw capture from `capture_gesture.py`, used for retraining | no |
| `data/sample_images/` | one calibration image per class, used by `gesture_probe.py` | no |

## Notes

The dataset used for the shipped model was 1328 images:

| Class | Images |
|---|---|
| `zero` (fist) | 407 |
| `one` | 407 |
| `none` | 514 |

Capture conditions matter more than the number. The current model was trained
on close-up hand shots with a clean background, which is why it works for the
start/stop node (where the hand fills much of the frame) but fails for the
follow node (where the whole body enters the frame). If you retrain, capture at
the **actual operating distance**, with the background you actually operate in.

See `docs/troubleshooting.md`, section 13 for the full post-mortem.