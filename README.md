# RDK X5 Gesture-Controlled Balance Car 
**English** | [简体中文](README.zh-CN.md)

<img width="900" height="506" alt="RDK X5 self-balancing car, browser teleop page and the one-hand start gesture" src="https://github.com/user-attachments/assets/d74f53a7-0aa6-4618-a1a6-da606472665c" />

https://github.com/user-attachments/assets/bb74d16a-0ec7-4972-bfbf-77669cc03329

*One-hand gesture starts the car and the browser HUD switches to RUNNING; a fist stops it.*

A two-wheel self-balancing car running ROS2 Humble on a D-Robotics RDK X5,
driven by an Edge Impulse gesture model and a browser-based teleoperation page.

Gesture semantics are deliberately simple and latched:

- **one** (index finger up) -> start and **keep going**
- **fist** -> **stop**
- **no gesture** -> does not change state

A second, experimental node steers by the horizontal position of the `one`
hand. It is kept in the repository for reference but is **not production
ready**; the reasons are documented rather than hidden.

---

## 1. What works

| Capability | Status | Node |
|---|---|---|
| Gesture start / stop (one = go, fist = stop) | working | `src/gesture_control.py` |
| Browser teleoperation, keyboard + on-screen pad | working | `src/web_teleop.py` |
| Live camera stream in the browser | working | `web_video_server` on port 8080 |
| Manual / gesture handover with 0.3 s release delay | working | `src/web_teleop.py` |
| Threshold calibration helper | working | `tools/gesture_probe.py` |
| Dataset capture helper | working | `tools/capture_gesture.py` |
| Gesture follow (steer by hand position) | **experimental, unreliable** | `src/gesture_follow.py` |

---

## 2. Hardware

| Part | Model / spec | Notes |
|---|---|---|
| Compute board | D-Robotics RDK X5, 8x Cortex-A55, aarch64 | Ubuntu 22.04.5, 2.6 GiB usable RAM |
| Chassis | Two-wheel self-balancing, STM32 controller | serial `/dev/ttyACM0`, CDC-ACM |
| Camera | USB UVC, 640x480 @ 30 fps, MJPEG | `/dev/video*` |
| Audio | USB sound card + mic | not used by any node here; the PortAudio apt packages are only a build dependency of `edge_impulse_linux` |
| Network | 2.4 GHz phone hotspot | the board has no wired link in the field |
| Power | On-board battery pack for the chassis | the board is powered from the chassis rail |

Full wiring notes, power budget and known hardware defects are in
[`docs/hardware.md`](docs/hardware.md).

---

## 3. Software stack

| Layer | Component | Version / note |
|---|---|---|
| OS | Ubuntu 22.04.5 LTS, aarch64 | kernel from the RDK X5 image |
| Middleware | ROS2 Humble | apt packages |
| Python | 3.10.12 | system interpreter |
| Camera driver | `usb_cam` | 640x480, `mjpeg2rgb` |
| Streaming | `web_video_server` | port 8080 |
| Inference | `edge_impulse_linux` | Linux AARCH64 build, float32 |
| Computer vision | OpenCV, NumPy | center crop + resize |

---

## 4. System architecture

```mermaid
flowchart TD
    CAM["USB camera<br/>640x480 @ 30 fps"]
    USBCAM["usb_cam<br/>mjpeg2rgb"]
    GC["gesture_control<br/>--drive"]
    GF["gesture_follow<br/>experimental"]
    WVS["web_video_server<br/>:8080"]
    WT["web_teleop<br/>:8090"]
    CD["car_driver<br/>serial bridge"]
    MCU["STM32<br/>chassis"]
    BROWSER["Browser<br/>operator's laptop"]

    CAM --> USBCAM
    USBCAM -->|"/image_raw"| GC
    USBCAM -->|"/image_raw"| GF
    USBCAM -->|"/image_raw"| WVS
    GC -->|"/vel_to_car"| CD
    GF -->|"/vel_to_car"| CD
    WT -->|"/vel_to_car"| CD
    GC -->|"/gesture/status"| WT
    WT -->|"HTTP :8090"| BROWSER
    WVS -.->|"MJPEG :8080"| BROWSER
    CD -->|"/dev/ttyACM0"| MCU
```

Only **one** node may publish `/vel_to_car` at a time. Three mechanisms keep
that true, described in section 8.

### 4.1 Topics

| Topic | Type | Publisher | Subscriber | Rate | Purpose |
|---|---|---|---|---|---|
| `/image_raw` | `sensor_msgs/Image` | `usb_cam` | gesture nodes, `web_video_server` | 30 Hz | camera frame, the real input |
| `/vel_to_car` | `interfaces/msg/Vel` | gesture node or `web_teleop` | `car_driver` | 20 Hz | velocity command |
| `/gesture/status` | `std_msgs/String` (JSON) | `gesture_control` | `web_teleop` | 8 Hz | gesture state for the HUD |

`/vel_to_car` uses the custom message `interfaces/msg/Vel`:

```
x = linear speed  (m/s)   positive = forward
y = unused        (always 0)
z = angular speed (rad/s) positive = one direction, calibrated on the car
```

`/cmd_vel` is **not** used on this vehicle.

### 4.2 `/gesture/status` payload

```json
{
  "mode": "startstop",
  "state": "RUNNING",
  "label": "one",
  "conf": 0.9731,
  "ok": true,
  "reason": "started",
  "linear": 0.12,
  "angular": 0.0,
  "offset": 0.0,
  "drive": true,
  "ts": 1798000000.0
}
```

`reason` takes one of `init`, `started`, `zero_stop`, `no_frame`,
`inference_error`.

### 4.3 Network ports

`<hostname>` throughout this document is the board's hostname, nothing else.
No IP address is written down anywhere, because the board gets a DHCP lease
that changes between sessions.

Find it on the board:

```bash
hostname          # e.g. ubuntu
```

So the actual URLs become `http://ubuntu.local:8080/...` and
`http://ubuntu.local:8090/`. The `.local` suffix is mDNS, which resolves on
Windows 10+, macOS and any Linux with `avahi-daemon` installed - it is present
by default on Ubuntu.

If `.local` does not resolve on your PC, fall back to the numeric address:

```bash
hostname -I        # on the board, prints the current lease
```

The startup banner of `web_teleop.py` prints the same hostname-based URL
automatically, so you never have to type an address.

| Port | Service | URL |
|---|---|---|
| 8080 | `web_video_server` | `http://<hostname>.local:8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25` |
| 8090 | `web_teleop` UI | `http://<hostname>.local:8090/` |

`web_teleop` HTTP endpoints:

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | GET | teleoperation page |
| `/gesture_status` | GET | proxied JSON for the HUD |
| `/cmd?v=<lin>&w=<ang>` | GET | manual velocity |
| `/stop` | GET | immediate stop |
| `/reset` | GET | key `R`, clears latches and hands control back to gestures |

---

## 5. Repository layout

```
rdk-x5-gesture-car/
├── README.md                  this file
├── LICENSE
├── .gitignore
├── requirements.txt
├── interfaces/                Vel message package, build this first
│   ├── msg/Vel.msg
│   ├── package.xml
│   └── CMakeLists.txt
├── src/
│   ├── gesture_control.py     start/stop node
│   ├── gesture_follow.py      follow node (experimental)
│   ├── web_teleop.py          web UI + keyboard + arbitration
│   └── camera_640.launch.py   camera pipeline
├── tools/
│   ├── gesture_probe.py       calibration helper
│   └── capture_gesture.py     dataset capture
├── scripts/
│   └── setup_env.sh           one-shot board setup
├── docs/
│   ├── architecture.md        data flow, arbitration, timing
│   ├── troubleshooting.md     13 real faults and their fixes
│   └── hardware.md            wiring, power, known defects
├── models/                    gesture.eim (14 MB, committed, see its README)
└── data/                      datasets (git-ignored, see its README)
```

The camera is assumed to be **mounted upright**, so there is no rotation node
and every consumer subscribes directly to `/image_raw`. If your camera happens
to be mounted upside down, either turn the mount around or insert a small
rotation node of your own between `usb_cam` and the consumers - but do not add
one to the launch file, otherwise everyone with a normal mount gets an inverted
picture.

`car_driver` is **not** included. It ships with the chassis vendor and lives in
a separate colcon workspace (`/home/sunrise/ros_ws/` on the reference vehicle).
Treat it as an external dependency.

The `Vel` message package **is** included, as `interfaces/`, because every node
depends on it and an incompatible `Vel` breaks everything at once. The message is
three floats, `x` / `y` / `z`, documented in section 4.1.

---

## 6. Quick start

### 6.0 Prerequisites

Three things must exist on the vehicle before anything here will run. Two you
provide, one is included in this repository.

**1. ROS2 Humble**

```bash
ls /opt/ros/humble/setup.bash
```

If that path is missing, install ROS2 Humble first. The rest of this section
assumes it is present.

**2. The `Vel` message package - included**

`interfaces/` in this repository is a complete, buildable message package, not
just a `.msg` file. Copy it into a colcon workspace and build:

```bash
mkdir -p ~/ros_ws/src
cp -r /path/to/rdk-x5-gesture-car/interfaces ~/ros_ws/src/
cd ~/ros_ws
colcon build --packages-select interfaces
source install/setup.bash
ros2 interface show interfaces/msg/Vel
```

The last command should print the message definition. If it prints nothing, the
overlay is not sourced, and every node will fail on
`from interfaces.msg import Vel`.

The definition itself is three floats:

```
float32 x
float32 y
float32 z
```

| Field | Meaning |
|---|---|
| `x` | linear speed, m/s, positive forward |
| `y` | unused, always 0 |
| `z` | angular speed, rad/s, sign depends on your chassis |

One caveat: `interfaces` is a very generic package name. If your workspace
already contains a package with that name, either merge the `Vel.msg` into it or
rename both the package and the import line at the top of every script.

If your chassis driver ships its own equivalent message, use that one and change
only the import - the field names `x` / `y` / `z` are what the code relies on.

**3. A chassis driver**

`car_driver` is vendor code and is not in this repository. It must subscribe to
`/vel_to_car` and write to the serial port. Check what it expects:

```bash
ros2 interface show interfaces/msg/Vel
ros2 run car_driver driver
```

### 6.1 Board preparation (once)

```bash
bash scripts/setup_env.sh
```

This installs the ROS2/audio packages, pins setuptools, installs
`edge_impulse_linux` with `--no-build-isolation`, creates 2 GiB of swap and
appends the two `source` lines to `~/.bashrc`. Closing and reopening a terminal
makes the environment available without typing `source` again.

### 6.2 Place the model and fix the paths

The model ships with the repository, so nothing needs to be exported:

```bash
mkdir -p /home/sunrise/ros_ws2/models
cp /path/to/rdk-x5-gesture-car/models/gesture.eim /home/sunrise/ros_ws2/models/
chmod +x /home/sunrise/ros_ws2/models/gesture.eim
```

`chmod +x` is not optional. Git does not store the executable bit for the
binary, and without it the nodes fail with a permission error instead of a
missing-model error, which sends you looking in the wrong place.

Both the model and the scripts have to land in a fixed layout, because the
commands in section 6.3 are absolute paths. On the reference vehicle it is:

```bash
/home/sunrise/ros_ws2/
├── models/gesture.eim        the model placed above
├── src/                      gesture_control.py, gesture_follow.py,
│                             web_teleop.py, camera_640.launch.py
└── tools/                    gesture_probe.py, capture_gesture.py
```

`src/` and `tools/` are copied into that tree, not into `ros_ws`: `ros_ws` is
the colcon workspace that only builds the `interfaces` package, `ros_ws2` is a
plain directory of Python scripts that are run directly with `python3`.

**If your deployment root is not `/home/sunrise/ros_ws2`**, every script carries
that path literally. Rewrite all of them in one shot before doing anything else:

```bash
cd /path/to/rdk-x5-gesture-car
grep -rn "/home/sunrise/ros_ws2" src tools
sed -i 's#/home/sunrise/ros_ws2#/your/actual/path#g' src/*.py tools/*.py
grep -rn "/home/sunrise/ros_ws2" src tools    # should print nothing
```

`src/*.py` and `tools/*.py` are the only files with a hard-coded path.
`scripts/setup_env.sh` uses `$HOME/ros_ws` and needs no edit.

Place the scripts only after the paths inside them are correct:

```bash
mkdir -p /home/sunrise/ros_ws2/{src,tools,models}
cp src/*        /home/sunrise/ros_ws2/src/
cp tools/*.py   /home/sunrise/ros_ws2/tools/
ls -l /home/sunrise/ros_ws2/src /home/sunrise/ros_ws2/tools
```

Also check the serial device, which differs between boards:

```bash
ls /dev/ttyACM* /dev/ttyUSB*
grep -rn "tty" src/*.py
```

The paths stay literal in the source on purpose. This is a single-vehicle
deployment, and an environment variable would add a failure mode while saving
one `sed` command.

### 6.3 Run

Three terminals. Order matters: chassis and camera first, gestures last.

```bash
# terminal 1 - chassis
ros2 run car_driver driver
```

```bash
# terminal 2 - camera pipeline, also starts the 8080 stream
ros2 launch /home/sunrise/ros_ws2/src/camera_640.launch.py
```

```bash
# terminal 3 - gesture start/stop, this node drives the car
python3 /home/sunrise/ros_ws2/src/gesture_control.py --drive
```

Open `http://<hostname>.local:8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25`
and confirm the picture is the right way up and running at roughly 30 fps. If
it is upside down, the camera is mounted inverted - turn the bracket, do not
patch the pipeline.

If no stream appears at all, check that `video_device` in
`camera_640.launch.py` matches the camera's actual `/dev/video*` index, which is
`/dev/video0` by default and is the first thing to edit when a second camera is
plugged in.

### 6.4 Verify the chain

```bash
ros2 topic hz /image_raw              # expect ~30
ros2 topic hz /vel_to_car             # expect ~20
ros2 topic echo /gesture/status       # expect 8 Hz JSON
```

---

## 7. Operating modes

### Mode A - gesture only

```bash
python3 src/gesture_control.py --drive
```

The node publishes `/vel_to_car` itself. Do not start `web_teleop.py`
alongside it: both publish the same topic.

### Mode B - web / keyboard, gesture as a copilot

```bash
python3 src/web_teleop.py
python3 src/gesture_control.py          # note: no --drive
```

Without `--drive` the gesture node only publishes `/gesture/status` and lets
`web_teleop` own `/vel_to_car`. The web page shows the gesture state in its
HUD and arbitrates:

- any keyboard or pad input takes control immediately
- 0.3 s after the last manual input, a `RUNNING` gesture takes control back
- `Space` pauses and **holds** the pause, so the car does not creep back to life
- `R` clears everything and hands control back to the gestures

### Mode C - follow (experimental)

```bash
python3 src/gesture_follow.py --debug
```

Read section 10 first. This mode does not reach a usable quality level.

https://github.com/user-attachments/assets/8d2cc5bd-046b-4dab-86b3-1bc816483632

*Follow mode in action: inference and steering respond, but the offset tracks the torso instead of the hand - the reason it was dropped. Analysis in section 10.*

---

## 8. Mutual exclusion

Three independent guards, because any one of them alone has failed in practice:

| Guard | Protects against | Where |
|---|---|---|
| `flock` on `/tmp/gesture_mode.lock` | `gesture_control` and `gesture_follow` running together | `gesture_follow.py` main() |
| TCP probe on port 8090 | `web_teleop` still holding `/vel_to_car` | `gesture_follow.py` check_port() |
| `--drive` flag | accidental double publisher in mode B | `gesture_control.py` |

If a start is refused, the node prints `[ABORT]` and exits with code 1. Clear
the occupant, do not loop the script.

---

## 9. Tuning

### `src/gesture_control.py`

| Constant | Value | Meaning |
|---|---|---|
| `CONF_THRESHOLD` | 0.80 | confidence needed for the `one` start |
| `ZERO_CONF` | 0.55 | confidence needed for the fist stop, lower on purpose |
| `ZERO_WINDOW` | 4 | sliding window length for the stop decision |
| `ZERO_HITS` | 2 | hits inside the window needed to stop |
| `START_FRAMES` | 2 | consecutive `one` frames to start |
| `LINEAR_SPEED` | 0.12 | cruise speed (m/s) |
| `INFER_HZ` | 8.0 | inference rate |
| `FRAME_TIMEOUT` | 0.6 | no frame for this long -> stop |
| `ROI_SIZE` | 320 | center crop fed to the model |
| `INPUT_SIZE` | 96 | model input edge |

The asymmetric thresholds are intentional. A false start is dangerous, a false
stop is not, so stopping is allowed to be much more sensitive than starting.
Measured stop latency: 0.25 s on a clean fist, 0.38 s when confidence hovers
around 0.6 during motion.

### `src/web_teleop.py`

| Constant | Value | Meaning |
|---|---|---|
| `PORT` | 8090 | HTTP server |
| `DEFAULT_LINEAR` | 0.20 | keyboard step speed |
| `DEFAULT_TURN` | 0.40 | keyboard turn speed |
| `MAX_LINEAR` | 0.60 | clamp |
| `MAX_TURN` | 0.80 | clamp |
| `WATCHDOG` | 0.35 | stop if no command within this window |
| `GESTURE_LINEAR` | 0.12 | speed used when gestures drive |
| `GESTURE_TIMEOUT` | 0.6 | gesture status considered stale after this |
| `HAND_BACK_DELAY` | 0.3 | delay before gestures regain control |

---

## 10. Known limitations

Stated plainly, because each one cost real debugging time.

**The follow mode does not work.** YCrCb skin segmentation picks the largest
skin-colored connected component, and at the operating distance that component
is the operator's arm and torso, not the hand. Measured `area` sits at 20-50%
of the crop where a hand alone should be 2-8%. As a result the centroid barely
moves when the hand does, and the horizontal offset has no physical meaning.
Tuning thresholds does not fix this; it is a domain-shift problem.
Full analysis in `docs/troubleshooting.md`, section 13.

**The serial link drops out under load.** `car_driver` has been killed by
`SerialException: write failed: [Errno 5] Input/output error`, preceded in
`dmesg` by `usb 1-1-port4: disabled by hub (EMI?), re-enabling`. `lsusb -t`
shows the serial port and the camera hanging off the **same** four-port hub, so
moving to another port does not help. Mitigations are listed in
`docs/hardware.md`.

**The model label is misspelled.** Edge Impulse holds `zore`, not `zero`. Every
comparison in this repository accepts both spellings.

---

## 11. Roadmap

- Retrain the gesture model with three direction classes (left / straight /
  right) captured at the real operating distance, so follow mode has a signal
  that actually tracks the hand instead of the operator's torso.

---

## 12. Further reading

- [`docs/architecture.md`](docs/architecture.md) - data flow, arbitration logic, timing budget
- [`docs/troubleshooting.md`](docs/troubleshooting.md) - 13 faults, symptom to root cause
- [`docs/hardware.md`](docs/hardware.md) - wiring, power, known defects
- [`models/README.md`](models/README.md) - the model binary, labels and training details

---

## License

MIT, see [LICENSE](LICENSE).
