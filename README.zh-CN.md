# RDK X5 手势控制自平衡小车

[English](README.md) | **简体中文**

<img width="900" height="506" alt="RDK X5 自平衡小车、浏览器遥操作页面与单手启动手势" src="https://github.com/user-attachments/assets/d74f53a7-0aa6-4618-a1a6-da606472665c" />

https://github.com/user-attachments/assets/bb74d16a-0ec7-4972-bfbf-77669cc03329

*单手手势启动小车，浏览器 HUD 同步切到 RUNNING；握拳即停止。*

一辆在 D-Robotics RDK X5 上运行 ROS2 Humble 的两轮自平衡小车，由 Edge Impulse
手势模型和浏览器遥操作页面驱动。

手势语义刻意做得极简，并且是锁存式的：

- **one**（竖起食指）→ 启动，并**保持前进**
- **fist**（握拳）→ **停止**
- **无手势** → 不改变状态

另有一个实验性节点，按 `one` 手势的水平位置做转向。它保留在仓库里作为参考，
但**不具备可用质量**；原因写进文档，而不是藏起来。

---

## 1. 哪些功能可用

| 能力 | 状态 | 节点 |
|---|---|---|
| 手势启停（one 走，fist 停） | 可用 | `src/gesture_control.py` |
| 浏览器遥操作，键盘 + 屏幕方向键 | 可用 | `src/web_teleop.py` |
| 浏览器里看实时图传 | 可用 | `web_video_server`，8080 端口 |
| 手动 / 手势接管，松手 0.3 s 后交还 | 可用 | `src/web_teleop.py` |
| 阈值标定辅助工具 | 可用 | `tools/gesture_probe.py` |
| 数据集采集辅助工具 | 可用 | `tools/capture_gesture.py` |
| 手势跟随（按手的位置转向） | **实验性，不可靠** | `src/gesture_follow.py` |

---

## 2. 硬件

| 部件 | 型号 / 规格 | 说明 |
|---|---|---|
| 计算板 | D-Robotics RDK X5，8 核 Cortex-A55，aarch64 | Ubuntu 22.04.5，可用内存 2.6 GiB |
| 底盘 | 两轮自平衡，STM32 主控 | 串口 `/dev/ttyACM0`，CDC-ACM |
| 摄像头 | USB UVC，640x480 @ 30 fps，MJPEG | `/dev/video*` |
| 音频 | USB 声卡 + 麦克风 | 本仓库没有任何节点用到；装 PortAudio 的 apt 包只是 `edge_impulse_linux` 的构建依赖 |
| 网络 | 2.4 GHz 手机热点 | 现场没有网线可用 |
| 供电 | 底盘的电池组 | 板子从底盘电源轨取电 |

接线细节、功耗预算和已知的硬件缺陷都写在
[`docs/hardware.md`](docs/hardware.md)（英文）。

---

## 3. 软件栈

| 层次 | 组件 | 版本 / 说明 |
|---|---|---|
| 系统 | Ubuntu 22.04.5 LTS，aarch64 | RDK X5 镜像自带内核 |
| 中间件 | ROS2 Humble | apt 安装 |
| Python | 3.10.12 | 系统解释器 |
| 相机驱动 | `usb_cam` | 640x480，`mjpeg2rgb` |
| 图传 | `web_video_server` | 8080 端口 |
| 推理 | `edge_impulse_linux` | Linux AARCH64 版本，float32 |
| 视觉处理 | OpenCV、NumPy | 中心裁剪 + 缩放 |

---

## 4. 系统架构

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

同一时刻只允许一个节点发布 `/vel_to_car`。三条独立机制保证这一点，见第 8 章。

### 4.1 话题

| 话题 | 类型 | 发布者 | 订阅者 | 频率 | 用途 |
|---|---|---|---|---|---|
| `/image_raw` | `sensor_msgs/Image` | `usb_cam` | 两个手势节点、`web_video_server` | 30 Hz | 相机画面，真正的输入 |
| `/vel_to_car` | `interfaces/msg/Vel` | 手势节点或 `web_teleop` | `car_driver` | 20 Hz | 速度指令 |
| `/gesture/status` | `std_msgs/String`（JSON） | `gesture_control` | `web_teleop` | 8 Hz | 供 HUD 显示的手势状态 |

`/vel_to_car` 用的是自定义消息 `interfaces/msg/Vel`：

```
x = linear speed  (m/s)   positive = forward
y = unused        (always 0)
z = angular speed (rad/s) positive = one direction, calibrated on the car
```

这辆车上**不用** `/cmd_vel`。

### 4.2 `/gesture/status` 载荷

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

`reason` 只会取 `init`、`started`、`zero_stop`、`no_frame`、`inference_error`
这五个值之一。

### 4.3 网络端口

本文档里的 `<hostname>` 指的就是板子的 hostname，没有别的含义。全文不写死任何 IP
地址，因为板子每次开机重新拿到的 DHCP 租约会变。

在板子上查：

```bash
hostname          # e.g. ubuntu
```

于是实际地址就是 `http://ubuntu.local:8080/...` 和 `http://ubuntu.local:8090/`。
`.local` 后缀靠 mDNS 解析，Windows 10+、macOS 以及任何装了 `avahi-daemon` 的
Linux 都能解析——Ubuntu 默认就装了。

如果电脑上 `.local` 解析不了，退回用数字地址：

```bash
hostname -I        # on the board, prints the current lease
```

`web_teleop.py` 启动时会自己把同样的 hostname 地址打印在横幅里，所以你不必手输地址。

| 端口 | 服务 | 地址 |
|---|---|---|
| 8080 | `web_video_server` | `http://<hostname>.local:8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25` |
| 8090 | `web_teleop` 页面 | `http://<hostname>.local:8090/` |

`web_teleop` 的 HTTP 接口：

| 接口 | 方法 | 用途 |
|---|---|---|
| `/` | GET | 遥操作页面 |
| `/gesture_status` | GET | 转发给 HUD 的 JSON |
| `/cmd?v=<lin>&w=<ang>` | GET | 手动速度 |
| `/stop` | GET | 立即停止 |
| `/reset` | GET | 对应按键 `R`，清锁存并把控制权交回手势 |

---

## 5. 仓库结构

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

（上面的目录树保留英文注释，便于和文件名逐行对照。）

相机假设是**正向安装**的，所以这里没有旋转节点，所有消费者直接订阅
`/image_raw`。如果你的相机恰好是倒装的，要么把支架转过来，要么自己在 `usb_cam`
和消费者之间插一个小旋转节点——但**不要**把它写进 launch 文件，否则所有正常安装
的人都会拿到一张颠倒的画面。

`car_driver`**不包含**在本仓库内。它是底盘厂商提供的，位于另一个 colcon 工作空间
（参考车上在 `/home/sunrise/ros_ws/`）。请把它当成外部依赖。

`Vel` 消息包**是**包含在内的，即 `interfaces/`，因为所有节点都依赖它，而一个不兼容
的 `Vel` 会让所有东西同时挂掉。这条消息就是三个 float，`x` / `y` / `z`，见 4.1 节。

---

## 6. 快速开始

### 6.0 前置条件

开跑之前车上必须有三样东西。两样要你自己准备，一样本仓库已经带了。

**1. ROS2 Humble**

```bash
ls /opt/ros/humble/setup.bash
```

这个路径不存在就先把 ROS2 Humble 装上。本节后面的内容都以它已装好为前提。

**2. `Vel` 消息包 —— 已包含**

本仓库的 `interfaces/` 是一个完整、可构建的消息包，不只是一个 `.msg` 文件。把它拷进
colcon 工作空间并编译：

```bash
mkdir -p ~/ros_ws/src
cp -r /path/to/rdk-x5-gesture-car/interfaces ~/ros_ws/src/
cd ~/ros_ws
colcon build --packages-select interfaces
source install/setup.bash
ros2 interface show interfaces/msg/Vel
```

最后一条命令应该能打印出消息定义。如果什么都不打印，说明 overlay 没 source 上，
之后每个节点都会在 `from interfaces.msg import Vel` 这一行报错。

消息定义本身是三个 float：

```
float32 x
float32 y
float32 z
```

| 字段 | 含义 |
|---|---|
| `x` | 线速度，m/s，正值前进 |
| `y` | 未使用，恒为 0 |
| `z` | 角速度，rad/s，正负方向取决于你的底盘 |

一个提醒：`interfaces` 这个名字非常通用。如果你工作空间里已经有一个同名包，要么把
`Vel.msg` 并进去，要么把包名和每个脚本顶部的 import 一起改掉。

如果你的底盘驱动自带等效消息，用它的就行，只改 import——代码依赖的是 `x` / `y` /
`z` 这三个字段名。

**3. 一个底盘驱动**

`car_driver` 是厂商代码，不在本仓库内。它必须订阅 `/vel_to_car` 并往串口写。先确认
它到底要什么：

```bash
ros2 interface show interfaces/msg/Vel
ros2 run car_driver driver
```

### 6.1 板端准备（只需一次）

```bash
bash scripts/setup_env.sh
```

这个脚本会装 ROS2 / 音频相关的包、固定 setuptools 版本、用
`--no-build-isolation` 装好 `edge_impulse_linux`、创建 2 GiB swap，并把两行
`source` 追加到 `~/.bashrc`。关掉终端重开一个，环境就自动生效，不用每次手打
`source`。

### 6.2 放模型、改路径

模型随仓库发布，不需要从 Edge Impulse 导出：

```bash
mkdir -p /home/sunrise/ros_ws2/models
cp /path/to/rdk-x5-gesture-car/models/gesture.eim /home/sunrise/ros_ws2/models/
chmod +x /home/sunrise/ros_ws2/models/gesture.eim
```

`chmod +x` 不是可选项。Git 不保存这个二进制文件的可执行位，少了这一步节点报的是
权限错误而不是“找不到模型”，会让你去错的地方排查。

模型和脚本都必须落在一套固定目录里，因为 6.3 节的命令是绝对路径。参考车上的布局是：

```bash
/home/sunrise/ros_ws2/
├── models/gesture.eim        the model placed above
├── src/                      gesture_control.py, gesture_follow.py,
│                             web_teleop.py, camera_640.launch.py
└── tools/                    gesture_probe.py, capture_gesture.py
```

`src/` 和 `tools/` 是拷进这套目录，而不是拷进 `ros_ws`：`ros_ws` 是只用来编译
`interfaces` 包的 colcon 工作空间，`ros_ws2` 是一个直接 `python3` 跑脚本的普通目录。

**如果你的部署根目录不是 `/home/sunrise/ros_ws2`**，每个脚本里都是硬写的这个路径。
先把它们一次性全改掉，再做别的事：

```bash
cd /path/to/rdk-x5-gesture-car
grep -rn "/home/sunrise/ros_ws2" src tools
sed -i 's#/home/sunrise/ros_ws2#/your/actual/path#g' src/*.py tools/*.py
grep -rn "/home/sunrise/ros_ws2" src tools    # should print nothing
```

`src/*.py` 和 `tools/*.py` 是唯一带硬编码路径的文件。
`scripts/setup_env.sh` 用的是 `$HOME/ros_ws`，不需要改。

确认路径都对之后，再把脚本放到位：

```bash
mkdir -p /home/sunrise/ros_ws2/{src,tools,models}
cp src/*        /home/sunrise/ros_ws2/src/
cp tools/*.py   /home/sunrise/ros_ws2/tools/
ls -l /home/sunrise/ros_ws2/src /home/sunrise/ros_ws2/tools
```

顺便确认串口设备，不同板子编号不一样：

```bash
ls /dev/ttyACM* /dev/ttyUSB*
grep -rn "tty" src/*.py
```

路径在源码里保持字面量是故意的。这是一台单车的部署，用环境变量只会多一个故障点，
省下的却只是一条 `sed`。

### 6.3 运行

三个终端。顺序有讲究：底盘和相机先起，手势节点最后。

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

打开 `http://<hostname>.local:8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25`，
确认画面方向正、帧率大概 30。如果画面是颠倒的，说明相机是倒装的——去转支架，不要改
流水线。

如果压根没有画面，先核对 `camera_640.launch.py` 里的 `video_device` 是否和相机实际
的 `/dev/video*` 编号一致；默认写的是 `/dev/video0`，接了第二颗摄像头时这里是最先要
改的地方。

### 6.4 验证链路

```bash
ros2 topic hz /image_raw              # expect ~30
ros2 topic hz /vel_to_car             # expect ~20
ros2 topic echo /gesture/status       # expect 8 Hz JSON
```

---

## 7. 运行模式

### 模式 A —— 只用手势

```bash
python3 src/gesture_control.py --drive
```

这个节点自己发布 `/vel_to_car`。不要再同时起 `web_teleop.py`：两者发的是同一个话题。

### 模式 B —— 网页 / 键盘，手势当副驾

```bash
python3 src/web_teleop.py
python3 src/gesture_control.py          # note: no --drive
```

不带 `--drive` 时，手势节点只发布 `/gesture/status`，把 `/vel_to_car` 让给
`web_teleop`。网页会把手势状态显示在 HUD 上，并按下面的规则仲裁：

- 任何键盘或屏幕按键输入立刻接管
- 手动输入停止 0.3 s 后，`RUNNING` 状态的手势重新接管
- `Space` 暂停并且**保持暂停**，小车不会自己悄悄恢复
- `R` 清空一切，把控制权交回手势

### 模式 C —— 跟随（实验性）

```bash
python3 src/gesture_follow.py --debug
```

先读第 10 章。这个模式达不到可用质量。

https://github.com/user-attachments/assets/8d2cc5bd-046b-4dab-86b3-1bc816483632

*跟随模式实拍：推理和转向都有响应，但偏移量跟的是躯干而不是手——这正是它被放弃的原因，分析见第 10 章。*

---

## 8. 互斥

三道互相独立的保险，因为实际调试中任何单独一道都失效过：

| 机制 | 防的是什么 | 位置 |
|---|---|---|
| `/tmp/gesture_mode.lock` 上的 `flock` | `gesture_control` 与 `gesture_follow` 同时运行 | `gesture_follow.py` 的 main() |
| 8090 端口的 TCP 探测 | `web_teleop` 还占着 `/vel_to_car` | `gesture_follow.py` 的 check_port() |
| `--drive` 开关 | 模式 B 下误开出第二个发布者 | `gesture_control.py` |

启动被拒绝时节点会打印 `[ABORT]` 并以返回码 1 退出。去清掉占用者，不要循环重跑脚本。

---

## 9. 参数调优

### `src/gesture_control.py`

| 常量 | 取值 | 含义 |
|---|---|---|
| `CONF_THRESHOLD` | 0.80 | 判定 `one` 启动所需置信度 |
| `ZERO_CONF` | 0.55 | 判定握拳停止所需置信度，故意压低 |
| `ZERO_WINDOW` | 4 | 停止判据的滑动窗口长度 |
| `ZERO_HITS` | 2 | 窗口内需要命中的次数才停 |
| `START_FRAMES` | 2 | 连续多少帧 `one` 才启动 |
| `LINEAR_SPEED` | 0.12 | 巡航速度（m/s） |
| `INFER_HZ` | 8.0 | 推理频率 |
| `FRAME_TIMEOUT` | 0.6 | 超过这么久没画面就停 |
| `ROI_SIZE` | 320 | 喂给模型的中心裁剪边长 |
| `INPUT_SIZE` | 96 | 模型输入边长 |

阈值不对称是有意的。误启动危险，误停车不危险，所以停车允许比启动敏感得多。实测停车
延迟：干净握拳 0.25 s；运动中置信度在 0.6 附近抖动时 0.38 s。

### `src/web_teleop.py`

| 常量 | 取值 | 含义 |
|---|---|---|
| `PORT` | 8090 | HTTP 服务端口 |
| `DEFAULT_LINEAR` | 0.20 | 键盘步进速度 |
| `DEFAULT_TURN` | 0.40 | 键盘转向速度 |
| `MAX_LINEAR` | 0.60 | 上限钳位 |
| `MAX_TURN` | 0.80 | 上限钳位 |
| `WATCHDOG` | 0.35 | 这段时间内没有指令就停 |
| `GESTURE_LINEAR` | 0.12 | 手势接管时用的速度 |
| `GESTURE_TIMEOUT` | 0.6 | 手势状态超过这个时间视为过期 |
| `HAND_BACK_DELAY` | 0.3 | 交还控制权前的延迟 |

---

## 10. 已知限制

摊开写，因为每一条都花过真实的调试时间。

**跟随模式不可用。** YCrCb 肤色分割挑的是最大的肤色连通域，而在实际工作距离上，那块
连通域是操作者的手臂和躯干，不是手。实测 `area` 占裁剪区的 20–50%，而单只手应该只有
2–8%。结果是手在动时质心几乎不动，水平偏移没有物理意义。调阈值解决不了，这是域偏移
问题。完整分析见 `docs/troubleshooting.md` 第 13 节（英文）。

**串口在高负载下会掉。** `car_driver` 被打挂过，报的是
`SerialException: write failed: [Errno 5] Input/output error`，`dmesg` 里在它之前
是 `usb 1-1-port4: disabled by hub (EMI?), re-enabling`。`lsusb -t` 显示串口和相机
挂在**同一个**四口 hub 上，所以换个口也没用。缓解办法列在 `docs/hardware.md`
（英文）。

**模型标签拼错了。** Edge Impulse 里存的是 `zore`，不是 `zero`。本仓库所有比较都同时
接受两种写法。

---

## 11. 路线图

- 用三个方向类（左 / 直行 / 右）在实际工作距离上采集数据、重训手势模型，让跟随模式
  拿到的是真的跟手走的信号，而不是跟躯干走。

---

## 12. 延伸阅读

以下三份详细文档为英文，技术术语用英文表述更精确：

- [`docs/architecture.md`](docs/architecture.md) —— 数据流、仲裁逻辑、时序预算
- [`docs/troubleshooting.md`](docs/troubleshooting.md) —— 13 个真实故障，从现象到根因
- [`docs/hardware.md`](docs/hardware.md) —— 接线、供电、已知缺陷
- [`models/README.md`](models/README.md) —— 模型二进制、标签与训练细节

---

## 许可证

MIT，见 [LICENSE](LICENSE)。

---

> 本文件是 `README.md` 的中文翻译，结构逐节对应。两者如有不一致，以英文版为准。
