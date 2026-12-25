#!/usr/bin/env python3
import os
import time
import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from cv_bridge import CvBridge

TOPIC = '/image_raw'
OUT_DIR = '/home/sunrise/ros_ws2/gesture_data'
ROI_SIZE = 320
OUT_SIZE = 96
WINDOW = 'gesture_capture'

class CaptureNode(Node):
    def __init__(self):
        super().__init__('gesture_capture')
        self.bridge = CvBridge()
        self.latest = None
        self.sub = self.create_subscription(Image, TOPIC, self.on_image, 10)

    def on_image(self, msg):
        try:
            self.latest = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as exc:
            self.get_logger().error('cv_bridge failed: %s' % str(exc))

def count_files(path):
    return len([n for n in os.listdir(path) if n.lower().endswith('.jpg')])

def next_index(path, prefix):
    mx = 0
    for name in os.listdir(path):
        if not name.lower().endswith('.jpg'):
            continue
        base = name[:-4]
        if not base.startswith(prefix + '_'):
            continue
        tail = base[len(prefix) + 1:]
        if tail.isdigit():
            mx = max(mx, int(tail))
    return mx + 1

def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    class_dirs = {}
    counts = {}
    for cls in ['zero', 'one', 'none']:
        d = os.path.join(OUT_DIR, cls)
        os.makedirs(d, exist_ok=True)
        class_dirs[cls] = d
        counts[cls] = count_files(d)

    rclpy.init()
    node = CaptureNode()
    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW, 800, 600)

    print('capture_gesture started')
    print('topic: ' + TOPIC)
    print('ROI: center %dx%d -> resize %dx%d' % (ROI_SIZE, ROI_SIZE, OUT_SIZE, OUT_SIZE))
    print('output: ' + OUT_DIR)
    print('keys: z=zero  o=one  n=none  q/ESC=quit')
    print('click the preview window first, then press keys')

    last_save = 0.0
    last_msg = ''

    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.03)
            if node.latest is None:
                cv2.waitKey(1)
                continue

            frame = node.latest.copy()
            h, w = frame.shape[:2]
            roi = min(ROI_SIZE, h, w)
            x0 = (w - roi) // 2
            y0 = (h - roi) // 2
            crop = frame[y0:y0 + roi, x0:x0 + roi]
            small = cv2.resize(crop, (OUT_SIZE, OUT_SIZE), interpolation=cv2.INTER_AREA)

            display = frame.copy()
            cv2.rectangle(display, (x0, y0), (x0 + roi, y0 + roi), (0, 255, 0), 2)
            cv2.putText(display, 'z=zero  o=one  n=none  q=quit', (10, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            cv2.putText(display,
                        'zero:%d  one:%d  none:%d' % (
                            counts['zero'], counts['one'], counts['none']),
                        (10, h - 14),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            if last_msg:
                cv2.putText(display, last_msg, (10, 50),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 200, 255), 2)

            cv2.imshow(WINDOW, display)
            key = cv2.waitKey(1) & 0xFF

            if key in (ord('q'), ord('Q'), 27):
                break

            cls = None
            if key in (ord('z'), ord('Z')):
                cls = 'zero'
            elif key in (ord('o'), ord('O')):
                cls = 'one'
            elif key in (ord('n'), ord('N')):
                cls = 'none'

            if cls is not None:
                now = time.time()
                if now - last_save < 0.12:
                    continue
                last_save = now
                idx = next_index(class_dirs[cls], cls)
                path = os.path.join(class_dirs[cls], '%s_%04d.jpg' % (cls, idx))
                ok = cv2.imwrite(path, small, [cv2.IMWRITE_JPEG_QUALITY, 95])
                if ok:
                    counts[cls] += 1
                    last_msg = 'saved ' + os.path.basename(path)
                    print(last_msg)
                else:
                    last_msg = 'save failed'
                    print(last_msg)
    except KeyboardInterrupt:
        pass
    finally:
        cv2.destroyAllWindows()
        try:
            node.destroy_node()
        except Exception:
            pass
        try:
            rclpy.shutdown()
        except Exception:
            pass
        print('capture_gesture stopped')

if __name__ == '__main__':
    main()