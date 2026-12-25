# models/

The Edge Impulse model binary is **not tracked by git**. It is about 15 MB,
which is fine for git but wasteful to version, and it changes on every
retrain.

## Expected file

```
models/gesture.eim
```

A Linux (AARCH64) Unoptimized (float32) build produced by Edge Impulse.

## How to obtain it

1. Open the Edge Impulse project used for training.
2. Go to **Deployment**, choose:
   - Target: **Linux (AARCH64)**
   - Optimizations: **Unoptimized (float32)**
3. Download the `.eim` file.
4. Place it at `models/gesture.eim` and make it executable:

```bash
chmod +x models/gesture.eim
```

## Why float32 and not int8

The int8 quantized build reached only **59.8%** on the validation set with
the same data, while the float32 build reached **100%**. With 1328 images
across three classes, post-training quantization has too few calibration
samples and the calibration step effectively fails. The int8 route was
abandoned. See `docs/troubleshooting.md`, section 6.

## Label set

The model was trained with three labels, and the third one is misspelled:

```
['none', 'one', 'zore']
```

`zore` is the fist / stop gesture, trained under the label `zero` but entered
as `zore` in the Edge Impulse dashboard. All nodes accept both spellings.
This single mismatch cost several days of debugging; see
`docs/troubleshooting.md`, section 7c.

## Model parameters

| Item | Value |
|---|---|
| Input | 96 x 96 RGB |
| Classes | 3 (`none`, `one`, `zore`) |
| Training images | 1328 (`zero` 407, `one` 407, `none` 514) |
| Validation accuracy | 100% (float32) |
| Inference rate used | 8 Hz |
| Input preprocessing | center 320x320 crop, resize to 96x96, RGB, packed int32 |

<img width="514" height="888" alt="Edge Impulse validation confusion matrix: none, one and zore each at 100%, overall accuracy 100%" src="https://github.com/user-attachments/assets/f321166e-6ffb-4888-bf07-6d733db73223" />

The packing step matters: `classify()` expects **one int32 per pixel**
(9216 values for a 96x96 image), not three floats per pixel. See
`docs/troubleshooting.md`, section 12.
