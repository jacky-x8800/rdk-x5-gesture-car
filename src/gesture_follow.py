#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gesture follow node -- EXPERIMENTAL, not production ready.

Mode 2: follow the "one" hand horizontally.

  one on the left    -> turn left
  one on the right   -> turn right
  one in the middle  -> go straight
  fist / no hand     -> stop

STATUS: this module is kept for reference only. It works end to end
(inference, /vel_to_car publishing, control loop) but the position source
is not reliable in the real scene: YCrCb skin segmentation locks onto the
operator's whole body instead of the hand, so the horizontal offset has no
physical meaning. See docs/troubleshooting.md, section 12.

It publishes /vel_to_car directly, so it must NOT run together with
gesture_control.py or web_teleop.py. A lock file and a port check enforce
that.

Usage:
  python3 gesture_follow.py
  python3 gesture_follow.py --debug
"""

import fcntl
import os
import socket
import sys
import threading
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge

from interfaces.msg import Vel
from edge_impulse_linux.image import ImageImpulseRunner

MODEL_PATH = "/home/sunrise/ros_ws2/models/gesture.eim"
TOPIC_IMAGE = "/image_raw"
TOPIC_CMD = "/vel_to_car"
LOCK_PATH = "/tmp/gesture_mode.lock"
WEB_TELEOP_PORT = 8090

# --- model ---
INPUT_SIZE = 96
CONF_THRESHOLD = 0.80
INFER_HZ = 8.0

# --- skin / hand position ---
ROI_SIZE = 320
SKIN_LOWER = (0, 133, 77)
SKIN_UPPER = (255, 173, 127)
SKIN_MIN_AREA_RATIO = 0.010

# --- drive ---
LINEAR_SPEED = 0.10
TURN_MAX = 0.50
TURN_DEADZONE = 0.12
TURN_SLOWDOWN = 0.40
TURN_SIGN = -1.0

TRACK_LOST_SEC = 1.0
PUB_HZ = 20.0


def make_features(bgr):
    """Pack RGB into one int32 per pixel, which is what classify() expects."""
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


def check_port(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


class FollowNode(Node):
    def __init__(self, runner, debug=False):
        super().__init__("gesture_follow")
        self.runner = runner
        self.debug = debug
        self.bridge = CvBridge()
        self.lock = threading.Lock()

        self.frame_time = 0.0
        self.label = "none"
        self.conf = 0.0
        self.infer_time = 0.0
        self.offset = 0.0
        self.blob_area = 0.0
        self.hand_ok = False
        self.hand_time = 0.0
        self.last_infer = 0.0
        self.last_print = 0.0

        self.linear = 0.0
        self.angular = 0.0

        self.pub = self.create_publisher(Vel, TOPIC_CMD, 10)
        self.sub = self.create_subscription(Image, TOPIC_IMAGE, self.on_image, 10)
        self.timer = self.create_timer(1.0 / PUB_HZ, self.tick)

    # ---------- perception ----------
    def crop_roi(self, frame):
        h, w = frame.shape[:2]
        s = min(ROI_SIZE, h, w)
        x0 = (w - s) // 2
        y0 = (h - s) // 2
        return frame[y0:y0 + s, x0:x0 + s], s

    def update_hand(self, frame):
        roi, s = self.crop_roi(frame)
        ycrcb = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
        mask = cv2.inRange(ycrcb, SKIN_LOWER, SKIN_UPPER)
        k = np.ones((5, 5), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)

        cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
        ok = False
        offset = 0.0
        area = 0.0
        if cnts:
            c = max(cnts, key=cv2.contourArea)
            area = cv2.contourArea(c)
            if area >= SKIN_MIN_AREA_RATIO * s * s:
                m = cv2.moments(c)
                if m["m00"] > 0:
                    cx = m["m10"] / m["m00"]
                    offset = (cx - s / 2.0) / (s / 2.0)
                    offset = max(-1.0, min(1.0, offset))
                    ok = True

        with self.lock:
            self.blob_area = area / float(s * s)
            self.hand_ok = ok
            if ok:
                self.offset = offset
                self.hand_time = time.time()

    def run_inference(self, frame):
        try:
            res = self.runner.classify(make_features(frame))
        except Exception as e:
            self.get_logger().warn("classify failed: %s" % e)
            return
        if "result" not in res:
            return
        probs = res["result"]["classification"]
        label = max(probs, key=probs.get)
        conf = float(probs[label])
        with self.lock:
            self.label = label
            self.conf = conf
            self.infer_time = time.time()

    def on_image(self, msg):
        try:
            frame = self.bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        except Exception as e:
            self.get_logger().warn("cv_bridge: %s" % e)
            return

        now = time.time()
        with self.lock:
            self.frame_time = now

        self.update_hand(frame)

        if now - self.last_infer >= 1.0 / INFER_HZ - 1e-6:
            self.last_infer = now
            self.run_inference(frame)

    # ---------- control ----------
    def tick(self):
        now = time.time()
        with self.lock:
            frame_age = now - self.frame_time if self.frame_time else 99.0
            one_ok = (self.label == "one"
                      and self.conf >= CONF_THRESHOLD
                      and now - self.infer_time < 1.0)
            hand_ok = self.hand_ok and (now - self.hand_time < TRACK_LOST_SEC)
            offset = self.offset
            label = self.label
            conf = self.conf
            area_pct = self.blob_area * 100.0

        lin = 0.0
        ang = 0.0
        if frame_age <= 0.5 and one_ok and hand_ok:
            a = abs(offset)
            if a <= TURN_DEADZONE:
                lin = LINEAR_SPEED
            else:
                t = (a - TURN_DEADZONE) / (1.0 - TURN_DEADZONE)
                t = min(1.0, t)
                ang = TURN_SIGN * TURN_MAX * t * (1.0 if offset > 0 else -1.0)
                lin = LINEAR_SPEED * (1.0 - TURN_SLOWDOWN * t)

        self.linear = lin
        self.angular = ang

        msg = Vel()
        msg.x = float(lin)
        msg.y = 0.0
        msg.z = float(ang)
        self.pub.publish(msg)

        if self.debug and now - self.last_print > 0.5:
            self.last_print = now
            print("[%s %.2f] hand=%s off=%+.2f area=%4.1f%% lin=%.2f ang=%+.2f"
                  % (label, conf, "Y" if hand_ok else "N", offset,
                     area_pct, lin, ang))

    def stop_car(self):
        try:
            msg = Vel()
            msg.x = 0.0
            msg.y = 0.0
            msg.z = 0.0
            for _ in range(5):
                self.pub.publish(msg)
        except Exception:
            pass


def main():
    if check_port(WEB_TELEOP_PORT):
        print("[ABORT] port %d busy, web_teleop.py is running." % WEB_TELEOP_PORT)
        print("        it also publishes %s, stop it first." % TOPIC_CMD)
        return 1

    lock_file = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("[ABORT] another gesture mode holds %s" % LOCK_PATH)
        print("        stop gesture_control.py first.")
        return 1

    if not os.path.isfile(MODEL_PATH):
        print("[ABORT] model not found: %s" % MODEL_PATH)
        return 1

    runner = ImageImpulseRunner(MODEL_PATH)
    try:
        info = runner.init()
    except Exception as e:
        print("[ABORT] runner init failed: %s" % e)
        return 1

    print("[INFO] labels: %s" % info["model_parameters"]["labels"])
    print("[INFO] mode: follow the one hand, fist or lost hand stops")
    print("[INFO] linear=%.2f turn_max=%.2f deadzone=%.2f sign=%+.1f"
          % (LINEAR_SPEED, TURN_MAX, TURN_DEADZONE, TURN_SIGN))

    rclpy.init()
    node = FollowNode(runner, debug="--debug" in sys.argv)

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        print("[INFO] shutting down, sending stop")
        node.stop_car()
        time.sleep(0.2)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        try:
            runner.stop()
        except Exception:
            pass
        lock_file.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())