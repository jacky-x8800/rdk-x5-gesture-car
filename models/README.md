# models/

The Edge Impulse model binary lives here.

## The file

```
models/gesture.eim
```

A Linux (AARCH64), Unoptimized (float32) build, 14.4 MB. It is **committed on
purpose**: at this size a clone should run without a training round, and the
model is the one piece of the pipeline that cannot be rebuilt from the source.

Git stores it without the executable bit, so after cloning:

```bash
chmod +x models/gesture.eim
```

Skip that and every node fails at load time with a permission error, not with
a missing-model error, which is confusing.

## Rebuilding it

1. Open the Edge Impulse project used for training.
2. Go to **Deployment**, choose:
   - Target: **Linux (AARCH64)**
   - Optimizations: **Unoptimized (float32)**
3. Download the `.eim` file.
4. Drop it in as `models/gesture.eim`, then `chmod +x` it as above.

A model binary is 14 MB. If you retrain repeatedly, commit only the build you
actually run, not every export.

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
