# Architecture

This document explains how the pieces fit together, why the arbitration is
shaped the way it is, and where the latency goes.

---

## 1. Node inventory

| Node | Language | Role | Publishes | Subscribes |
|---|---|---|---|---|
| `usb_cam` | C++ | camera driver | `/image_raw` | — |
| `web_video_server` | C++ | MJPEG over HTTP | — | `/image_raw` |
| `gesture_control` | Python | model inference, state machine | `/vel_to_car` (only with `--drive`), `/gesture/status` | `/image_raw` |
| `gesture_follow` | Python | model inference + skin centroid | `/vel_to_car` | `/image_raw` |
| `web_teleop` | Python | HTTP server + arbitration | `/vel_to_car` | `/gesture/status` |
| `car_driver` | Python | serial bridge | — | `/vel_to_car` |

`car_driver` is the only node that touches the serial port. It must never run
twice: the second instance fails to open `/dev/ttyACM0` and, depending on the
launch order, may steal bytes from the first.

---

## 2. Why `usb_cam` runs at 640x480

The board runs 1920x1080 without success, and at the resolutions it *does*
accept the CPU cost is prohibitive. `usb_cam` with `mjpeg2rgb` spends a large
share of one core just decoding. At 640x480 @ 30 fps the whole camera chain
sits at roughly 150-250 MB RSS and a moderate single-core load, which leaves
room for inference.

Consequence: the model sees a 640x480 frame, and the center 320x320 crop is
what actually reaches the network. Anything outside that crop is invisible to
the gesture logic. A hand at the edge of the frame is simply not detected, and
this is a design limit, not a bug.

---

## 3. Camera topic naming

The reference build assumes the camera is **mounted upright**, so there is no
rotation stage in the pipeline. `usb_cam` publishes `/image_raw` directly and
every consumer - the gesture nodes, the streaming server, the calibration and
capture tools - subscribes to that same topic.

This is a deliberate simplification for portability. The original prototype had
a small rotation script inserted between the driver and the consumers, because
that particular camera happened to be bolted on upside down. Keeping it would
mean anyone with a normal mount sees an inverted picture and gives gestures
that feel sideways, so it was removed from the reference design.

If your camera is inverted, two options:

| Option | How |
|---|---|
| Fix the mount | rotate the bracket 180 degrees, no software change |
| Add a rotation node | insert your own node between `usb_cam` and the consumers, republish under the same `/image_raw` name or introduce a new topic and point the subscribers at it |

If you take the second route, note that a 180 degree rotation is **not** a
mirror: left stays left. A horizontal flip would invert steering direction and
break the follow node's sign convention in a way that is hard to spot.

One consequence worth remembering: because there is exactly one image topic,
every consumer sees the same picture. If the operator sees an upright stream
but gestures behave inverted, the problem is in the model or the threshold, not
in the pipeline.

---

## 4. Gesture state machine

`gesture_control.py` runs three timers:

| Timer | Rate | Work |
|---|---|---|
| `infer_tick` | 8 Hz | crop, infer, update counters, maybe change state |
| `pub_tick` | 20 Hz | publish the current velocity |
| `status_tick` | 8 Hz | publish the JSON for the HUD |

Inference is deliberately slower than publishing. The car needs a 20 Hz
command stream to feel smooth, but the model only needs 8 Hz to be responsive,
and 8 Hz keeps the CPU free.

### 4.1 Asymmetric thresholds

The two transitions are not symmetrical:

```
one,  conf >= 0.80, 2 consecutive frames   -> RUNNING
fist, conf >= 0.55, 2 hits in last 4 frames -> STOPPED
```

A false start drives the car forward unexpectedly, which is dangerous. A false
stop merely stops the car, which is safe. So stopping is allowed to be much
more sensitive.

The sliding window on the stop path exists because the stop gesture is always
given **while the car is moving**. Body sway and camera shake push confidence
down on individual frames, and a strict "two consecutive frames above 0.80"
rule meant the operator had to hold the fist for one to two seconds. With a
4-frame window that tolerates two misses, the same gesture stops the car in
0.25-0.38 s while still requiring two positive frames, which keeps ordinary
hand noise from triggering it.

### 4.2 Latching

`none` does not change state. Once `RUNNING`, the car keeps running until it
sees a fist. This was an explicit product decision: the operator should be able
to lower their hand and walk alongside the car without it stopping.

The safety net is `FRAME_TIMEOUT`. If no image arrives for 0.6 s the node calls
`stop("no_frame")`, so a dead camera or a crashed driver does not leave the car
driving on stale belief.

---

## 5. Arbitration in `web_teleop.py`

Mode B has two controllers feeding one topic, so the page decides who wins.

```
              manual input (keyboard / pad)
                        │
                        ▼
              ┌──────────────────┐
              │  manual active?  │──yes──▶ publish manual velocity
              └────────┬─────────┘
                       │ no (0.3 s since last input)
                       ▼
              ┌──────────────────┐
              │ paused by Space? │──yes──▶ publish zero, stay paused
              └────────┬─────────┘
                       │ no
                       ▼
              ┌──────────────────┐
              │ gesture RUNNING  │──yes──▶ publish GESTURE_LINEAR
              │ and status fresh │
              └────────┬─────────┘
                       │ no
                       ▼
                  publish zero
```

Design points that were learned the hard way:

**No latching override.** An earlier version set a `manual_override` flag that
only cleared when the gesture node reported `STOPPED`. Two consequences: a
manual nudge silently disabled gestures for the rest of the session, and the
flag lived in the process, so restarting the gesture node did not clear it. The
current design has no latch at all - manual input is edge-triggered and expires
after `HAND_BACK_DELAY`.

The `manual_override` key survives in the status JSON because the page reads
it, but it is now **derived every tick** from the live decision
(`source == 'manual'`) rather than stored as history. If you ever find it stuck
at a fixed value, the assignment is missing - that bug existed for a while and
made the HUD silently stop showing "manual override active".

**`Space` holds a pause, it does not just stop.** If `Space` only published a
zero velocity, the arbitration would hand control back to a `RUNNING` gesture
0.3 s later and the car would drive off. So `Space` sets a `paused` flag, and
only `R` clears it.

**`R` resets everything.** It clears pressed keys, drops the pause and hands
control to gestures. This is the recovery path when the operator loses track of
what state the page is in.

**HUD fields must match the payload.** The status JSON contains `state`,
`label`, `conf`, `ok` - not `running`, `confidence`, `recognized`. A mismatch
here is silent: the HUD freezes at `STOPPED / 0.000` while the car behaves
correctly, which sends you hunting in the wrong file.

---

## 6. Why a watchdog exists

`WATCHDOG = 0.35` inside `web_teleop` stops the car if no HTTP command arrives
within that window. The page sends `v` and `w` continuously while a key is
held, so a closed tab, a sleeping laptop or a dropped Wi-Fi link all decay to a
stop instead of leaving the last velocity applied forever.

`car_driver` has no equivalent watchdog of its own. This is a known gap: if the
publisher dies without a final zero, the chassis keeps the last command until
something else publishes. A zero-on-timeout in the driver is on the roadmap.

---

## 7. Latency budget

Measured end to end, gesture to wheel:

| Stage | Cost |
|---|---|
| camera exposure + driver | 33 ms per frame, ~1 frame |
| crop + resize + pack (320 -> 96) | 3-6 ms |
| model inference, float32, 96x96 | 15-35 ms on this board |
| frame accumulation for 2-frame confirmation | +125 ms at 8 Hz |
| publish period jitter | up to 50 ms at 20 Hz |
| serial write + STM32 loop | 10-30 ms |
| **total, typical** | **250-400 ms** |

Two implications:

1. Start and stop cannot be instant. Two-frame confirmation is a quarter of a
   second by construction; one frame would be faster but far too easy to
   trigger accidentally.
2. Any closed-loop visual control (like the follow node) inherits this delay,
   and a human in the loop adds their own reaction time on top. That is why
   position-based steering oscillates so readily.

---

## 8. QoS choices

`gesture_control.py` subscribes to `/image_raw` with:

```python
QoSProfile(depth=1,
           reliability=ReliabilityPolicy.BEST_EFFORT,
           history=HistoryPolicy.KEEP_LAST)
```

Best-effort with depth 1 is correct for images. A dropped frame is worthless -
the next one arrives in 33 ms - and a reliable queue would make the node
process stale frames while the car keeps moving. Depth 1 also bounds memory,
which matters on a 2.6 GiB board.

The trade-off is that the subscriber must not be slow. If inference blocks for
longer than the publish interval, frames are dropped, which is intended.

---

## 9. File responsibilities

| File | Owns |
|---|---|
| `src/gesture_control.py` | threshold logic, start/stop state machine, status JSON |
| `src/web_teleop.py` | HTTP server, HTML/JS page, keyboard mapping, arbitration, watchdog |
| `src/gesture_follow.py` | skin segmentation, centroid, steering map, mutual exclusion |
| `tools/gesture_probe.py` | read-only observation at 4 Hz, no publishing |
| `tools/capture_gesture.py` | dataset capture |
| `src/camera_640.launch.py` | `usb_cam` + `web_video_server` |

Detection logic and publishing logic are kept apart on purpose. `gesture_probe`
publishes nothing, so it is safe to run while anything else is running, which
makes it the right tool for calibrating thresholds.

---

## 10. Static layout on the board

| Path | Content | Editable |
|---|---|---|
| `/home/sunrise/ros_ws2/` | the scripts in this repository | yes, freely |
| `/home/sunrise/ros_ws/` | `car_driver`, `controller`, `interfaces` | usually left alone |
| `/home/sunrise/ros_ws2/models/gesture.eim` | model binary | replaced on retrain |

`ros_ws` is built with colcon and provides the `interfaces` message package and
the chassis driver. `ros_ws2` is a plain directory of Python scripts, not a
colcon package, so nothing needs rebuilding when a script changes.