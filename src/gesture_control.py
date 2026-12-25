#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gesture start/stop node (rollback version).

Only one behaviour differs from the working version:
  one  -> start and KEEP RUNNING
  zero -> stop
  none -> does NOT stop the car any more

Usage:
  python3 gesture_control.py            # mux mode, web_teleop.py drives
  python3 gesture_control.py --drive    # standalone, this node drives
"""

import os
import sys
import json
import time

import numpy as np
import cv2

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, HistoryPolicy
from sensor_msgs.msg import Image
from std_msgs.msg import String
from cv_bridge import CvBridge

from edge_impulse_linux.image import ImageImpulseRunner
from interfaces.msg import Vel

MODEL_PATH = "/home/sunrise/ros_ws2/models/gesture.eim"

IMAGE_TOPIC = "/image_raw"
VEL_TOPIC = "/vel_to_car"
STATUS_TOPIC = "/gesture/status"

MODE_NAME = "startstop"

INPUT_SIZE = 96
ROI_SIZE = 320
CONF_THRESHOLD = 0.80
ZERO_CONF = 0.55
ZERO_WINDOW = 4
ZERO_HITS = 2
INFER_HZ = 8.0
PUB_HZ = 20.0
STATUS_HZ = 8.0

START_FRAMES = 2
STOP_FRAMES = 2

LINEAR_SPEED = 0.12
FRAME_TIMEOUT = 0.6

DIRECT_DRIVE = "--drive" in sys.argv

ST_RUN = "RUNNING"
ST_STOP = "STOPPED"


def make_features(bgr):
    h, w = bgr.shape[:2]
    side = min(ROI_SIZE, h, w)
    y0 = (h - side) // 2
    x0 = (w - side) // 2
    crop = bgr[y0:y0 + side, x0:x0 + side]
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    small = cv2.resize(rgb, (INPUT_SIZE, INPUT_SIZE),
                       interpolation=cv2.INTER_AREA)
    px = small.reshape(-1).astype(np.int32).tolist()
    return [(px[i] << 16) | (px[i + 1] << 8) | px[i + 2]
            for i in range(0, len(px), 3)]


class GestureControl(Node):
    def __init__(self, runner):
        super().__init__("gesture_control")
        self.runner = runner
        self.bridge = CvBridge()

        qos = QoSProfile(depth=1,
                         reliability=ReliabilityPolicy.BEST_EFFORT,
                         history=HistoryPolicy.KEEP_LAST)
        self.sub = self.create_subscription(Image, IMAGE_TOPIC,
                                            self.on_image, qos)
        self.status_pub = self.create_publisher(String, STATUS_TOPIC, 10)
        if DIRECT_DRIVE:
            self.vel_pub = self.create_publisher(Vel, VEL_TOPIC, 10)
        else:
            self.vel_pub = None

        self.frame = None
        self.frame_ts = 0.0

        self.state = ST_STOP
        self.label = "none"
        self.conf = 0.0
        self.reason = "init"
        self.consec_one = 0
        self.consec_zero = 0
        self.zero_buf = []
        self.linear = 0.0
        self.angular = 0.0

        self.create_timer(1.0 / INFER_HZ, self.infer_tick)
        self.create_timer(1.0 / PUB_HZ, self.pub_tick)
        self.create_timer(1.0 / STATUS_HZ, self.status_tick)

        print("[MODE] " + ("standalone direct drive" if DIRECT_DRIVE
                           else "mux (status only, web_teleop drives)"))
        print("[INFO] one = start / zero = stop / none will NOT stop")

    def on_image(self, msg):
        self.frame = self.bridge.imgmsg_to_cv2(msg, "bgr8")
        self.frame_ts = time.time()

    def start(self):
        self.state = ST_RUN
        self.reason = "started"
        self.consec_one = 0
        self.consec_zero = 0
        self.zero_buf = []
        print("[STATE] RUNNING (started by one)")

    def stop(self, reason, now=None):
        if self.state == ST_RUN:
            print("[STATE] STOPPED (" + reason + ")")
        self.state = ST_STOP
        self.reason = reason
        self.consec_one = 0
        self.consec_zero = 0
        self.zero_buf = []

    def infer_tick(self):
        now = time.time()
        if self.frame is None or (now - self.frame_ts) > FRAME_TIMEOUT:
            self.stop("no_frame", now)
            return
        try:
            res = self.runner.classify(make_features(self.frame))
            cls = res["result"]["classification"]
            cls = {str(k): float(v) for k, v in cls.items()}
            label = max(cls, key=cls.get)
            conf = cls[label]
        except Exception as exc:
            self.stop("inference_error", now)
            print("[WARN] inference failed: " + str(exc))
            return

        self.label = label
        self.conf = conf

        # one needs high confidence: a false start is dangerous
        if label == "one" and conf >= CONF_THRESHOLD:
            self.consec_one += 1
        else:
            self.consec_one = 0

        # zero uses a lower threshold plus a sliding window, because the stop
        # gesture is always given while the car is moving and the hand shakes
        hit = 1 if (label in ("zero", "zore") and conf >= ZERO_CONF) else 0
        self.zero_buf.append(hit)
        if len(self.zero_buf) > ZERO_WINDOW:
            self.zero_buf.pop(0)
        zero_hits = sum(self.zero_buf)

        if self.state == ST_STOP:
            if self.consec_one >= START_FRAMES:
                self.start()
        else:
            if zero_hits >= ZERO_HITS:
                self.stop("zero_stop", now)

    def pub_tick(self):
        if self.state == ST_RUN:
            self.linear = LINEAR_SPEED
        else:
            self.linear = 0.0
        self.angular = 0.0
        if self.vel_pub is not None:
            msg = Vel()
            msg.x = float(self.linear)
            msg.y = 0.0
            msg.z = float(self.angular)
            self.vel_pub.publish(msg)

    def status_tick(self):
        payload = {
            "mode": MODE_NAME,
            "state": self.state,
            "label": self.label,
            "conf": round(self.conf, 4),
            "ok": bool(
                (self.label in ("zero", "zore") and self.conf >= ZERO_CONF)
                or (self.label == "one" and self.conf >= CONF_THRESHOLD)
            ),
            "reason": self.reason,
            "linear": round(self.linear, 3),
            "angular": round(self.angular, 3),
            "offset": 0.0,
            "drive": DIRECT_DRIVE,
            "ts": round(time.time(), 2),
        }
        msg = String()
        msg.data = json.dumps(payload)
        self.status_pub.publish(msg)


def main():
    if not os.path.exists(MODEL_PATH):
        print("[FATAL] model not found: " + MODEL_PATH)
        sys.exit(1)

    rclpy.init()
    runner = ImageImpulseRunner(MODEL_PATH)
    info = runner.init()
    print("[MODEL] labels: " + str(info["model_parameters"]["labels"]))

    node = GestureControl(runner)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        print("\n[EXIT] Ctrl+C received.")
    finally:
        if node.vel_pub is not None:
            for _ in range(3):
                msg = Vel()
                msg.x = 0.0
                msg.y = 0.0
                msg.z = 0.0
                node.vel_pub.publish(msg)
                time.sleep(0.03)
        runner.stop()
        try:
            node.destroy_node()
        except Exception:
            pass
        if rclpy.ok():
            rclpy.shutdown()
        print("[EXIT] done.")


if __name__ == "__main__":
    main()

