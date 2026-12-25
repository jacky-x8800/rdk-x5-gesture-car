# Troubleshooting log

Thirteen real faults, in the order they appeared. Each entry records the
symptom, how it was isolated, the actual root cause, and the fix. Several of
these looked like configuration mistakes and were not; that is why they are
written down.

---

## 1. 1920x1080 camera fails to start, and 640x480 still burns CPU

**Symptom.** `usb_cam` at 1920x1080 exits during startup. At the resolutions it
<img width="737" height="669" alt="Edge Impulse SDK probe on the RDK X5: model labels and correct classification for none, one and zore" src="https://github.com/user-attachments/assets/fc16615c-e8c6-4dbe-9e2b-27a58b7b7d7a" />

does accept, one core runs hot and the rest of the pipeline starves.

**Isolation.** Restart the camera node at successively lower resolutions and
watch `top` alongside `ros2 topic hz /image_raw`.

**Root cause.** The camera negotiates MJPEG and the node converts to RGB on the
CPU. Full-HD frames exceed what the board sustains alongside inference, and the
USB link itself is shared with the serial port (see entry 9), so bandwidth is
contended.

**Fix.** Fix the pipeline at 640x480 @ 30 fps with `mjpeg2rgb`. The model only
ever consumes the center 320x320 crop, so the extra pixels were being thrown
away anyway.

---

## 2. Port 8080 shows an empty topic list

**Symptom.** Opening `http://<hostname>.local:8080` renders the `web_video_server` page
but the topic dropdown is empty, and no stream appears.

**Isolation.** `ros2 topic list` shows `/image_raw` exists. The page is
reachable, so the network is fine.

**Root cause.** Two separate causes stacked:

1. `ros-humble-web-video-server` was not installed. The page was being served
   by something else, or a stale build.
2. `web_video_server` requires an explicit `?topic=` parameter. Passing nothing
   does not default to the first topic.

**Fix.**

```bash
sudo apt-get install -y ros-humble-web-video-server
```

and always use the full URL:

```
http://<hostname>.local:8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25
```

---

## 3. The image is upside down (mounting issue, not a bug)

**Symptom.** The stream is rotated 180 degrees. Gestures can still be
recognised, because the model mostly keys on hand shape rather than absolute
position, which makes an orientation fault look like a display problem.

**Root cause.** The camera bracket is mounted inverted relative to the chassis.

**Fix.** Turn the bracket around. That is the whole fix, and it is the one the
reference build uses: no rotation node, a single `/image_raw` topic, one code
path for everybody.

Only if the mount cannot be changed, insert a rotation stage of your own
between `usb_cam` and the consumers and repoint the subscribers. Do not ship
that as the default - it inverts the picture for everyone whose camera is
already the right way up.

Note that a 180 degree rotation is not a mirror. Left stays left, so steering
logic can map image `x` to direction directly. A horizontal flip would not have
that property, and it silently reverses the follow node's sign convention.

---

## 4. `pip install edge_impulse_linux` fails with a parse error

**Symptom.**

```
InvalidRequirement: Parse error at "'"
```

**Isolation.** The package builds in an isolated environment by default. Its
`setup.cfg` contains:

```
install_requires = file: requirements.txt
```

**Root cause.** `file:` relative references in `install_requires` are only
resolved by recent setuptools. The board ships an older version, and inside the
isolated build environment that older version cannot parse the entry.

**Fix.** All three steps are needed; skipping any one reproduces the error.

```bash
sudo apt-get install -y python3-pyaudio python3-six portaudio19-dev libportaudio2
python3 -m pip install --user --upgrade "setuptools>=68,<80" wheel
python3 -m pip install --user --no-build-isolation edge_impulse_linux
```

The apt step matters because the package declares PortAudio through cffi, and
without the headers and the prebuilt `python3-pyaudio`, the build fails later
with a different and much less obvious error.

---

## 5. Upgrading setuptools breaks colcon

**Symptom.** After installing the board toolchain, `colcon build` in
`/home/sunrise/ros_ws` fails on dependency resolution.

**Root cause.** Following entry 4 with an unpinned upgrade pulled setuptools to
84.2.1. `colcon-core` on this image requires an older setuptools and breaks on
the newer resolver behaviour.

**Fix.** Pin below the breaking version:

```bash
python3 -m pip install --user "setuptools>=68,<80"
```

The result on this board was 79.0.1. Keep the pin: reinstalling anything that
pulls setuptools forward will reintroduce the failure.

---

## 6. The int8 model only reaches 59.8%

**Symptom.** Same dataset, same architecture: the float32 build validates at
100%, the int8 quantized build at 59.8%.

**Isolation.** Deploy both variants from the same Edge Impulse project and run
them against the same held-out images.

**Root cause.** Post-training quantization calibrates on a sample of the
training data. With 1328 images across three classes, the calibration set is
too small and too narrow, so the activation ranges are badly estimated. This is
a data-volume problem, not a model-capacity problem.

**Fix.** Abandon int8. Use **Unoptimized (float32)**, `Linux (AARCH64)` target.
Inference at 96x96 float32 costs 15-35 ms on this board, which is well inside
the 125 ms budget at 8 Hz.

Quantization-aware training would be the correct long-term answer, but it needs
more data than exists here.

---

## 7. The gesture is recognised but the car will not move

This was the longest hunt of the project, and it had **three independent
causes** stacked on top of each other. Fixing one revealed the next, which is
why it felt like nothing was working.

### 7a. `manual_override` survives a restart

**Symptom.** The gesture node logs `[STATE] RUNNING (started by one)` but
`/vel_to_car` stays at zero, and the HUD says "manual override active".

**Root cause.** `web_teleop.py` held `manual_override` as a plain process
variable. Restarting the gesture node cleared the gesture side but not the web
side, so the page still believed a human had taken over.

**Fix.** Two changes: remove the latch entirely (see entry 10 and
`docs/architecture.md` section 5), and if you are still debugging an old build,
restart `web_teleop.py` rather than only the gesture node.

### 7b. Field names in the status payload did not match the consumers

**Symptom.** After 7a, still zero velocity, and the HUD permanently showed
`STOPPED` with confidence `0.000` even while `ros2 topic echo` showed high
confidence.

**Isolation.** Compare the JSON actually published against the keys each
consumer reads.

**Root cause.** `web_teleop.py` gated publishing on `g.get('running')`, but the
gesture payload has no `running` field - it has `state`. `bool(None)` is
`False`, so the velocity was never sent. On the page, the JavaScript read
`d.running`, `d.confidence` and `d.recognized`, none of which exist either.

This failure mode is nasty because it is silent: no exception, no log line,
just a car that does not move.

**Fix.** Five substitutions:

| Wrong | Right |
|---|---|
| `g.get('running')` in the publish gate | drop the key, gate on `state == 'RUNNING'` |
| `speed` | `linear` |
| `d.running` | `d.state === 'RUNNING'` |
| `d.confidence` | `d.conf` |
| `d.recognized` | `d.ok` |

### 7c. The model label is spelled `zore`

**Symptom.** After 7a and 7b, `ros2 topic echo /gesture/status` showed frames
like:

```json
{"label": "zore", "conf": 0.9912, "ok": false, "state": "RUNNING"}
```

Confidence 0.99 with `ok: false`. Logically impossible unless a string
comparison is failing.

**Isolation.** Print the label list straight from the model:

```bash
python3 -c "
from edge_impulse_linux.image import ImageImpulseRunner as R
r = R('models/gesture.eim')
print(repr(r.init()['model_parameters']['labels']))
r.stop()"
```

Output:

```
['none', 'one', 'zore']
```

**Root cause.** The class was entered as `zore` in the Edge Impulse dashboard
during training. `O` and `R` transposed. Every comparison in the code used
`"zero"`, so:

- `elif label == "zero"` never fired, the stop path was dead, and the car could
  not be stopped once started
- `self.label in ("one", "zero")` was never true for the fist, so `ok` was
  permanently `false`

This single typo sat behind everything: the car would start and then never
stop, and the HUD always looked wrong.

**Fix.** Accept both spellings everywhere:

```python
elif label in ("zero", "zore"):          # stop path
and self.label in ("one", "zero", "zore")  # ok flag
```

Renaming the class in Edge Impulse and retraining is the clean fix, but the
compatibility patch is what shipped, and it costs nothing to keep.

**Lesson.** When a confidence score contradicts a boolean in the same payload,
suspect label strings before suspecting the model.

---

## 8. `RCLError: rcl_shutdown already called` on Ctrl+C

**Symptom.** Stopping the node prints a traceback about shutting down twice.

**Root cause.** The `finally` block calls `rclpy.shutdown()`, and on Ctrl+C the
context may already be down.

**Fix.** Guard it:

```python
if rclpy.ok():
    rclpy.shutdown()
```

Every node in `src/` uses this form.

---

## 9. The chassis serial link drops out and kills the driver

**Symptom.** `car_driver` exits with:

```
serial.serialutil.SerialException: write failed: [Errno 5] Input/output error
```

**Isolation.**

```bash
dmesg -T | tail -40
```

shows:

```
usb 1-1-port4: disabled by hub (EMI?), re-enabling...
usb 1-1-port4: USB disconnect
```

followed by repeated re-enumeration of `ttyACM0`.

```bash
lsusb -t
```

shows both devices on **one** four-port hub:

```
Bus 01.Port1: root_hub
  └─ Port1: Hub, 4 ports
       ├─ Port1: cdc_acm      <- STM32 serial
       └─ Port4: uvcvideo     <- camera
```

**Root cause.** Electromagnetic interference, most likely from the motor
drivers, hitting the shared hub. The `(EMI?)` in the kernel message is the
kernel's own diagnosis, not a guess. Because serial and camera share the hub, a
single disturbance can take out both.

**Why "try another USB port" does nothing.** Every port on that hub sees the
same event. The ports are not independent.

**Mitigations, cheapest first:**

| Measure | Cost | Expected effect |
|---|---|---|
| Separate the serial and camera onto different hubs | low | removes shared-failure coupling |
| Short, shielded USB cables | low | fewer induced transients |
| Route cables away from motor leads, add ferrite cores | low | reduces pickup |
| Check battery voltage under load | low | brownout also presents this way |
| Powered hub | medium | decouples board power from device current |
| ADUM3160 / ADUM4160 USB isolator | medium | galvanic isolation, usually decisive |
| Catch `SerialException` in `car_driver` and reopen | none | does not prevent the drop, but survives it |

**Status: not fully resolved.** Physical mitigation has not been completed; the
workaround in use is replugging. A reconnect loop in `car_driver` is the
pragmatic next step, since it converts a fatal crash into a two-second gap.

---

## 10. Two publishers fight over `/vel_to_car`

**Symptom.** The car stutters or behaves erratically, and which controller
appears to win changes second to second.

**Root cause.** A ROS2 topic accepts any number of publishers. With both the
gesture node and `web_teleop` publishing at 20 Hz, the subscriber receives an
interleaved stream and the last writer wins on every cycle.

**Fix.** Three guards, because each alone proved insufficient:

1. `gesture_control.py` only publishes when started with `--drive`. In mode B
   it publishes status only.
2. `gesture_follow.py` refuses to start if port 8090 is open, which means
   `web_teleop` is alive.
3. `gesture_follow.py` takes an exclusive `flock` on `/tmp/gesture_mode.lock`,
   which keeps it from running alongside `gesture_control.py`.

A refused start prints `[ABORT]` and exits 1. Clear the occupant; do not retry
in a loop.

---

## 11. Stopping takes far too long

**Symptom.** The fist gesture is recognised, but the car keeps driving for a
second or two before stopping.

**Isolation.** Log confidence per frame while giving the stop gesture with the
car moving.

**Root cause.** The stop path used the same `CONF_THRESHOLD = 0.80` as the
start path, plus a requirement for two consecutive qualifying frames. While the
car moves, the hand shakes and the frame content shifts, so confidence wanders
in the 0.6-0.7 band. Every frame below 0.80 reset the counter to zero, so the
operator had to land two lucky frames in a row.

**Fix.** A separate, more permissive rule for stopping:

```python
ZERO_CONF = 0.55     # lower than CONF_THRESHOLD on purpose
ZERO_WINDOW = 4      # look at the last 4 frames
ZERO_HITS = 2        # 2 hits inside the window is enough
```

A sliding window tolerates one or two weak frames instead of restarting from
scratch. Measured latency afterwards:

| Condition | Stop latency |
|---|---|
| clean fist, conf ~0.98 | 0.25 s |
| conf hovering 0.6-0.7 | 0.38 s |
| one weak frame interspersed | 0.38 s |

The asymmetry is safe precisely because stopping is the safe direction: a false
stop costs nothing, a false start is dangerous.

---

## 12. `could not broadcast input array from shape (27648,) into shape (9216,)`

**Symptom.** Inference fails on every frame:

```
[WARN] classify failed: could not broadcast input array from shape (27648,) into shape (9216,)
```

`label` stays `none` forever, so nothing ever triggers.

**Root cause.** `ImageImpulseRunner.classify()` expects **one packed int32 per
pixel** - 9216 values for a 96x96 image. The failing code passed three
normalized floats per pixel, 96 x 96 x 3 = 27648 values. 27648 and 9216 differ
by exactly the channel count, which is the giveaway.

**Fix.** Pack RGB into a single integer per pixel:

```python
px = small.reshape(-1).astype(np.int32).tolist()
return [(px[i] << 16) | (px[i + 1] << 8) | px[i + 2]
        for i in range(0, len(px), 3)]
```

Note that this is *not* the same as dividing by 127.5 and subtracting one. The
SDK does its own normalization internally; feeding it pre-normalized floats is
both the wrong shape and the wrong scale.

**Detection tip.** If the two shapes differ by a factor of 3, it is channels.
If they are unrelated, it is resolution.

---

## 13. The follow mode never became usable

**Symptom.** The follow node runs, infers, publishes, and the debug line looks
plausible - but the steering is meaningless. The car turns the wrong way
sometimes, and does not turn at all other times.

**Isolation.** Add a `blob_area` field to the debug output: the fraction of the
crop occupied by the largest skin-colored component.

**Measured result:**

```
[none 1.00] hand=Y off=+0.30 area= 4.6%
[none 0.97] hand=Y off=+0.16 area=28.1%
[one  0.73] hand=Y off=+0.23 area=51.0%
[none 1.00] hand=Y off=+0.54 area=20.3%
```

A hand at the operating distance should occupy 2-8% of the crop. Values of
20-51% mean the largest skin-colored component is the **operator's arm and
torso**, not the hand.

**Root cause.** Domain shift, in two directions at once:

1. **Geometry.** The person stands in front of the camera to be seen, so the
   whole body enters the crop. The centroid is then dominated by the torso, and
   moving the hand barely shifts it. When the large contour happens to break,
   the "largest component" jumps to a different object and the offset spikes
   from `-0.73` to `+0.55`.
2. **Model input.** The model was trained on close-up hand shots. Fed a full
   torso, it flickers between `one` and `none` at 8 Hz - visible as
   `one 0.95 / one 0.82 / none 0.60 / none 0.70 / one 0.97` in consecutive
   samples - so even the enable signal is unstable.

**Why parameter tuning does not help.** `SKIN_LOWER`, `SKIN_UPPER`,
`SKIN_MIN_AREA_RATIO` and `TURN_DEADZONE` all operate downstream of a centroid
that is measuring the wrong object. Making the threshold stricter just makes it
fail differently. There is no value of `TURN_SIGN` that fixes a signal with no
physical meaning.

**What would actually work.**

| Approach | Change |
|---|---|
| Retrain with direction classes | add `one_left` / `one_mid` / `one_right`, capture at the real operating distance **with the body in frame**, resize the full frame rather than center-cropping so the horizontal position survives |
| Discrete commands | keep three classes but treat them as gears, add hysteresis + frame hold + slew limiting so the output is smooth despite a discrete decision |

**Status.** The node is kept in `src/gesture_follow.py` for reference. It works
mechanically - inference, publishing, control loop, mutual exclusion - and fails
only in perception. Section 10 of the README treats this as the project's
primary open limitation.

**Transferable lesson.** A model that scores 100% on its validation set can be
worthless in the field if the validation set shares the deployment's blind spot.
The validation split was random over close-up shots, so it never tested the one
condition that mattered: a different framing distance.
