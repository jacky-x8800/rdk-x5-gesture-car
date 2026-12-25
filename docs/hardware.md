# Hardware

Bill of materials, wiring, power, and the physical defects that shaped the
software.

---

## 1. Bill of materials

| # | Part | Specification | Qty | Notes |
|---|---|---|---|---|
| 1 | Main board | D-Robotics RDK X5 | 1 | 8x Cortex-A55, aarch64, 2.6 GiB usable RAM |
| 2 | Storage | microSD, 32 GB or larger, class 10 | 1 | the board boots from SD |
| 3 | Chassis | Two-wheel self-balancing, STM32 controller | 1 | includes motors, encoders, IMU, motor drivers |
| 4 | Camera | USB UVC, 640x480 @ 30 fps, MJPEG capable | 1 | mounted upright in the reference build |
| 5 | USB hub | 4-port, bus-powered | 1 | **shared by serial and camera, see section 4** |
| 6 | Battery | chassis pack | 1 | also feeds the board rail |
| 7 | Network | 2.4 GHz phone hotspot | — | the board has no wired link in the field |
| 8 | Audio | USB sound card + microphone | 0-1 | optional, only for the abandoned voice experiments |

---

## 2. Board specification as measured

| Item | Value |
|---|---|
| Architecture | aarch64 |
| OS | Ubuntu 22.04.5 LTS |
| Kernel | RDK X5 vendor image |
| CPU | 8 cores, Cortex-A55 |
| RAM | 2.6 GiB usable (reported by `free -h`) |
| Python | 3.10.12 |
| ROS2 | Humble, apt install |
| Swap added | 2 GiB file, see `scripts/setup_env.sh` |

2.6 GiB is the binding constraint. Rough steady-state budget:

| Component | RSS |
|---|---|
| camera chain (`usb_cam` + `web_video_server`) | 150-250 MB |
| `gesture_control` including model | 200-300 MB |
| `web_teleop` | 60-100 MB |
| `car_driver` | 40-60 MB |
| OS + ROS2 daemon | 500-600 MB |
| **total** | **~1.1-1.3 GB** |

That leaves roughly 1.3 GB free, which is comfortable for the stack above and
nothing more. Never run RViz2 on the board; run it on the PC and let it
subscribe over the network.

---

## 3. Wiring topology

```
                    ┌──────────────┐
                    │   RDK X5     │
                    │              │
                    │  USB 3.0 ────┼──┐
                    └──────────────┘  │
                                      │
                            ┌─────────▼─────────┐
                            │   4-port USB hub  │
                            └──┬─────────────┬──┘
                               │             │
                     ┌─────────▼──┐   ┌──────▼────────┐
                     │ cdc_acm    │   │ uvcvideo      │
                     │ STM32      │   │ USB camera    │
                     │ /dev/ttyACM0│  │ /dev/video0   │
                     └─────────┬──┘   └───────────────┘
                               │
                     ┌─────────▼─────────┐
                     │  STM32 chassis    │
                     │  encoders, IMU,   │
                     │  motor drivers    │
                     └─────────┬─────────┘
                               │
                     ┌─────────▼─────────┐
                     │  two hub motors   │
                     └───────────────────┘
```

The camera in the reference build is mounted upright, so there is no rotation
stage: `usb_cam` publishes `/image_raw` and every consumer subscribes to it.
If you mount yours inverted, fix the bracket rather than adding software - it
keeps the pipeline at one image topic and one code path.

### Verified topology

```bash
lsusb -t
```

```
Bus 01.Port1: root_hub
  └─ Port1: Hub, 4 ports
       ├─ Port1: cdc_acm        <- STM32 serial
       └─ Port4: uvcvideo       <- camera
```

Serial and camera share one hub. This single fact invalidates the usual advice
to "try a different USB port", and it is the root of the instability in
section 4.

---

## 4. Known hardware defect: USB dropouts under load

**Symptom.** `car_driver` dies with:

```
serial.serialutil.SerialException: write failed: [Errno 5] Input/output error
```

**Kernel evidence.**

```
usb 1-1-port4: disabled by hub (EMI?), re-enabling...
usb 1-1-port4: USB disconnect
```

**Interpretation.** Electromagnetic interference, most plausibly from the motor
drivers, corrupting traffic on the shared hub. The kernel's own message names
EMI as the suspected cause.

**Why this is worse than a single dead device.** Because serial and camera sit
on the same hub, one disturbance can drop both. Losing the camera also trips
`FRAME_TIMEOUT` in the gesture node, so a single EMI event stops the car twice
over - which, by luck, is the safe direction.

**Mitigation ladder, cheapest first.**

| Level | Measure | Notes |
|---|---|---|
| 1 | Put serial and camera on separate hubs | removes the shared-failure path |
| 2 | Short, shielded USB cables | fewer induced transients |
| 3 | Route cables away from motor leads, add ferrite cores | cheap, often enough |
| 4 | Measure battery voltage under load | a brownout looks identical to EMI |
| 5 | Powered hub | decouples board current from device current |
| 6 | ADUM3160 / ADUM4160 USB isolator | galvanic isolation, usually decisive |
| 7 | `SerialException` catch and reopen in `car_driver` | does not prevent the drop, survives it |

**Status: unresolved.** Only level 1 has been partially attempted. The current
workaround is replugging the cable. Level 7 is the highest-value software fix:
catch `SerialException` in `car_driver`, close the port, reopen it after a short
delay, and re-send the last command instead of exiting.

---

## 5. Chassis interface

| Item | Value |
|---|---|
| Device | `/dev/ttyACM0`, CDC-ACM |
| Controller | STM32 |
| Direction | one-way in practice: ROS2 commands go down, nothing comes up |
| ROS2 topic | `/vel_to_car`, type `interfaces/msg/Vel` |
| Message fields | `x` = linear, `y` = unused, `z` = angular |

## 6. Power

- The board is fed from the chassis rail, so motor current spikes are visible
  on the board supply.
- A brownout presents exactly like an EMI dropout: USB disconnect, then
  re-enumeration. Measure the rail under load before blaming the cable.
- Keep the camera and serial on short runs; long cables pick up more.

---

## 7. Network

The vehicle has no wired link. It joins a 2.4 GHz phone hotspot, and the PC
joins the same hotspot.

The board is always addressed by **hostname**, never by a raw IP. The lease
changes between sessions, so a hardcoded address goes stale silently and the
symptom looks like a dead service.

```bash
hostname          # e.g. ubuntu, so the SSH target is sunrise@ubuntu.local
hostname -I       # only when mDNS does not resolve from your PC
```

| Item | Note |
|---|---|
| Band | 2.4 GHz, more range than 5 GHz through a room |
| Address | mDNS `<hostname>.local`, DHCP underneath |
| Ports used | 8080 streaming, 8090 teleoperation |
| Latency | adequate for 480x360 MJPEG at quality 25 |

If `.local` does not resolve, the PC is missing mDNS - present by default on
macOS and Ubuntu, needs Bonjour or a recent Windows 10+ build. Fall back to the
numeric output of `hostname -I`, read fresh every session.

---

## 8. Startup checklist

Physical, before any software:

1. Battery charged and connected; the board boots and reaches a shell.
2. Camera LED on; `ls /dev/video*` lists a device.
3. `ls /dev/ttyACM0` exists.
4. Chassis standing and balanced on a level surface, wheels clear of obstacles.
5. Wi-Fi connected; `hostname -I` gives an address, and the PC can ping it.

Then the three-terminal sequence in the README, section 6.3.
