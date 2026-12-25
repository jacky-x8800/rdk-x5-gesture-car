#!/usr/bin/env python3
import time

import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
from edge_impulse_linux.image import ImageImpulseRunner

MODEL_PATH = "/home/sunrise/ros_ws2/models/gesture.eim"
IMAGE_TOPIC = "/image_raw"
ROI_SIZE = 320
INPUT_SIZE = 96
INFER_HZ = 4.0
FRAME_TIMEOUT = 0.6

def make_features(bgr):
    h, w = bgr.shape[:2]
    side = min(ROI_SIZE, h, w)
    y0 = (h - side) // 2
    x0 = (w - side) // 2
    crop = bgr[y0:y0 + side, x0:x0 + side]
    rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
    small = cv2.resize(rgb, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_AREA)
    px = small.reshape(-1).tolist()
    feats = []
    for i in range(0, len(px), 3):
        r = px[i]
        g = px[i + 1]
        b = px[i + 2]
        feats.append((r << 16) | (g << 8) | b)
    return feats

class GestureProbe(Node):
    def __init__(self):
        super().__init__("gesture_probe")
        self.bridge = CvBridge()
        self.latest_frame = None
        self.latest_time = 0.0

        self.runner = ImageImpulseRunner(MODEL_PATH)
        info = self.runner.init()
        self.labels = info["model_parameters"]["labels"]
        print("model loaded, labels=%s" % self.labels)

        self.image_sub = self.create_subscription(
            Image, IMAGE_TOPIC, self.on_image, 1
        )
        self.timer = self.create_timer(1.0 / INFER_HZ, self.on_timer)

    def on_image(self, msg):
        try:
            self.latest_frame = self.bridge.imgmsg_to_cv2(
                msg, desired_encoding="bgr8"
            )
            self.latest_time = time.monotonic()
        except Exception as exc:
            self.get_logger().warning("image convert failed: %s" % exc)

    def on_timer(self):
        now = time.monotonic()
        if self.latest_frame is None or now - self.latest_time > FRAME_TIMEOUT:
            print("no frame from %s" % IMAGE_TOPIC)
            return

        feat = make_features(self.latest_frame)
        res = self.runner.classify(feat)
        cls = res.get("result", {}).get("classification", {})
        if not cls:
            print("no classification:", res)
            return

        cls = {str(k): float(v) for k, v in cls.items()}
        label = max(cls, key=cls.get)
        conf = cls[label]
        scores = " ".join("%s=%.3f" % (k, v) for k, v in cls.items())
        print("label=%-4s conf=%.3f | %s" % (label, conf, scores))

    def close(self):
        try:
            self.runner.stop()
        except Exception:
            pass

def main():
    rclpy.init()
    node = GestureProbe()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.close()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()

if __name__ == "__main__":
    main()