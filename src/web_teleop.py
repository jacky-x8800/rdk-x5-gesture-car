#!/usr/bin/env python3
import json
import socket
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from interfaces.msg import Vel

PORT = 8090
DEFAULT_LINEAR = 0.20
DEFAULT_TURN = 0.40
MAX_LINEAR = 0.60
MAX_TURN = 0.80
WATCHDOG = 0.35
GESTURE_LINEAR = 0.12
GESTURE_TIMEOUT = 0.6
HAND_BACK_DELAY = 0.3

NODE = None

HTML = r'''<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Car Teleop</title>
<style>
html, body { margin: 0; padding: 0; background: #111; color: #eee; font-family: sans-serif; }
body { text-align: center; padding: 14px; }
h2 { margin: 6px 0 12px 0; font-size: 22px; }
#cam { width: min(92vw, 640px); height: auto; border: 1px solid #444; background: #000; }
.keys { margin: 12px 0 6px 0; }
.key { display: inline-block; min-width: 46px; padding: 8px 10px; margin: 3px;
       border: 1px solid #555; border-radius: 8px; background: #222; font-size: 20px; }
.key.on { background: #1f8a4c; border-color: #2fd67a; color: #fff; }
.info { margin: 6px 0; font-size: 15px; color: #bbb; }
#status { margin-top: 8px; font-size: 16px; color: #7fd1ff; }
#ghud { width: min(92vw, 640px); margin: 12px auto 0 auto; padding: 10px 12px;
        border: 1px solid #444; border-radius: 10px; background: #1b1b1b;
        text-align: left; font-size: 15px; line-height: 1.75; }
#g-state { display: inline-block; padding: 2px 8px; border-radius: 6px;
           background: #555; color: #fff; font-weight: bold; margin-bottom: 4px; }
#g-result { font-weight: bold; color: #ffcc66; }
.g-row { color: #ddd; }
</style>
</head>
<body>
<h2>WASD Teleop</h2>
<img id="cam" alt="camera">
<div class="keys">
  <span class="key" id="k-w">W</span>
  <span class="key" id="k-a">A</span>
  <span class="key" id="k-s">S</span>
  <span class="key" id="k-d">D</span>
</div>
<div class="info">W/S forward/back, A/D left/right. Press together for curves.</div>
<div class="info">+/- linear speed, [/] turn speed, R reset, SPACE stop</div>
<div id="status"></div>
<div id="ghud">
  <div><span id="g-state">GESTURE: --</span></div>
  <div id="g-result">识别结果: --</div>
  <div class="g-row" id="g-label">当前标签: --</div>
  <div class="g-row" id="g-conf">置信度: --</div>
  <div class="g-row" id="g-reason">原因: --</div>
  <div class="g-row" id="g-source">控制源: --</div>
</div>
<script>
const host = window.location.hostname;
document.getElementById('cam').src = 'http://' + host +
  ':8080/stream?topic=/image_raw&type=mjpeg&width=480&height=360&quality=25';

let linear = 0.20;
let turn = 0.40;
const MAX_LINEAR = 0.60;
const MAX_TURN = 0.80;
const keys = new Set();

function clamp(x, lo, hi) {
  return Math.max(lo, Math.min(hi, x));
}

function round3(x) {
  return Math.round(x * 1000) / 1000;
}

function updateStatus() {
  const names = ['w', 'a', 's', 'd'];
  for (const k of names) {
    const el = document.getElementById('k-' + k);
    if (el) el.className = 'key' + (keys.has(k) ? ' on' : '');
  }
  document.getElementById('status').textContent =
    'line=' + linear.toFixed(2) + ' m/s   turn=' + turn.toFixed(2) + ' rad/s';
}

function currentCmd() {
  let v = 0.0;
  let w = 0.0;
  const fwd = keys.has('w') || keys.has('q') || keys.has('e');
  const back = keys.has('s');
  if (fwd && !back) v = linear;
  else if (back && !fwd) v = -linear;

  const left = keys.has('a') || keys.has('q');
  const right = keys.has('d') || keys.has('e');
  if (left && !right) w = -turn;
  else if (right && !left) w = turn;

  return [v, w];
}

function sendCmd() {
  const cmd = currentCmd();
  const url = '/cmd?v=' + cmd[0].toFixed(3) + '&w=' + cmd[1].toFixed(3);
  fetch(url, {cache: 'no-store'}).catch(function() {});
}

function sendStop() {
  fetch('/stop', {cache: 'no-store'}).catch(function() {});
}

const codeMap = {
  KeyW: 'w', KeyA: 'a', KeyS: 's', KeyD: 'd', KeyQ: 'q', KeyE: 'e'
};

window.addEventListener('keydown', function(e) {
  const code = e.code;
  if (codeMap[code]) {
    e.preventDefault();
    if (!e.repeat) {
      keys.add(codeMap[code]);
      updateStatus();
      sendCmd();
    }
    return;
  }

  if (code === 'Space') {
    e.preventDefault();
    keys.clear();
    updateStatus();
    sendStop();
    return;
  }

  if (e.repeat) {
    return;
  }

  if (code === 'Equal' || code === 'NumpadAdd') {
    e.preventDefault();
    linear = clamp(round3(linear * 1.12), 0.03, MAX_LINEAR);
    updateStatus();
    sendCmd();
  } else if (code === 'Minus' || code === 'NumpadSubtract') {
    e.preventDefault();
    linear = clamp(round3(linear * 0.88), 0.03, MAX_LINEAR);
    updateStatus();
    sendCmd();
  } else if (code === 'BracketLeft') {
    e.preventDefault();
    turn = clamp(round3(turn * 0.88), 0.05, MAX_TURN);
    updateStatus();
    sendCmd();
  } else if (code === 'BracketRight') {
    e.preventDefault();
    turn = clamp(round3(turn * 1.12), 0.05, MAX_TURN);
    updateStatus();
    sendCmd();
  } else if (code === 'KeyR') {
    e.preventDefault();
    keys.clear();
    linear = 0.20;
    turn = 0.40;
    updateStatus();
    fetch('/reset', {cache: 'no-store'}).catch(function() {});
  }
});

window.addEventListener('keyup', function(e) {
  const code = e.code;
  if (codeMap[code]) {
    e.preventDefault();
    keys.delete(codeMap[code]);
    updateStatus();
    sendCmd();
  } else if (code === 'Space') {
    e.preventDefault();
  }
});

function stopAll() {
  keys.clear();
  updateStatus();
  sendStop();
}

window.addEventListener('blur', stopAll);
document.addEventListener('visibilitychange', function() {
  if (document.hidden) stopAll();
});
window.addEventListener('pagehide', stopAll);

setInterval(function() {
  if (keys.size > 0) {
    sendCmd();
  }
}, 50);

const REASON_TEXT = {
  waiting: '等待手势',
  one_confirm: '检测到 one，确认中',
  zero_confirm: '检测到 zero，确认中',
  zero_hold: 'zero 停止状态',
  started: '手势 one 启动',
  running: 'one 保持中',
  zero_stop: 'zero 手势停止',
  none_timeout: '无手势超时自动停止',
  no_frame: '相机无画面，自动停止',
  no_gesture_wait: '未检测到手势，等待自动停车',
  inference_error: '推理异常，已停车'
};

function updateGestureHud(d) {
  const stateEl = document.getElementById('g-state');
  const resultEl = document.getElementById('g-result');
  const labelEl = document.getElementById('g-label');
  const confEl = document.getElementById('g-conf');
  const reasonEl = document.getElementById('g-reason');
  const sourceEl = document.getElementById('g-source');

  if (!d || !d.fresh) {
    stateEl.textContent = 'GESTURE: OFFLINE';
    stateEl.style.background = '#444';
    resultEl.textContent = '识别结果: 未收到手势节点状态';
    resultEl.style.color = '#ff8877';
    labelEl.textContent = '当前标签: --';
    confEl.textContent = '置信度: --';
    reasonEl.textContent = '原因: gesture_control 未运行或已断开';
    sourceEl.textContent = '控制源: ' + (d && d.source === 'manual' ? '手动键盘优先' : '待机');
    return;
  }

  const state = d.state || 'STOPPED';
  const running = (state === 'RUNNING');
  const label = String(d.label || 'none').toUpperCase();
  const conf = Number(d.conf || 0).toFixed(3);
  const recognized = !!d.ok;

  stateEl.textContent = 'GESTURE: ' + (running ? 'RUNNING / 运行' : 'STOPPED / 停止');
  stateEl.style.background = running ? '#1f8a4c' : '#555';
  labelEl.textContent = '当前标签: ' + label;
  confEl.textContent = '置信度: ' + conf;

  if (recognized) {
    resultEl.textContent = '识别成功: ' + label + ' ' + conf;
    resultEl.style.color = '#2fd67a';
  } else if (label === 'NONE') {
    resultEl.textContent = '未检测到 0/1 手势 (NONE)';
    resultEl.style.color = '#ffcc66';
  } else {
    resultEl.textContent = '识别置信度不足: ' + label + ' ' + conf;
    resultEl.style.color = '#ffcc66';
  }

  let reason = REASON_TEXT[d.reason] || d.reason || '--';
  if (d.manual_override && state === 'RUNNING') {
    reason += '；手动控制已接管，需先做 zero/none 复位手势';
  }
  reasonEl.textContent = '原因: ' + reason;

  let sourceText = '待机';
  if (d.source === 'manual') sourceText = '手动键盘优先';
  else if (d.source === 'gesture') sourceText = '手势控制';
  else if (d.manual_override) sourceText = '手动接管中';
  sourceEl.textContent = '控制源: ' + sourceText;
}

function refreshGesture() {
  fetch('/gesture_status', {cache: 'no-store'})
    .then(function(r) { return r.json(); })
    .then(updateGestureHud)
    .catch(function() {
      updateGestureHud(null);
    });
}

setInterval(refreshGesture, 200);
refreshGesture();

updateStatus();
</script>
</body>
</html>
'''

class TeleopNode(Node):
    def __init__(self):
        super().__init__('wasd_web_teleop')
        self.pub = self.create_publisher(Vel, 'vel_to_car', 10)
        self.lock = threading.Lock()
        self.v = 0.0
        self.w = 0.0
        self.last_cmd_time = 0.0
        self.last_source = 'idle'
        self.manual_override = False
        self.paused = False
        self.last_gs_state = ''
        self.was_manual = False
        self.release_time = 0.0
        self.gesture_status = {}
        self.gesture_time = 0.0

        self.gesture_sub = self.create_subscription(
            String, '/gesture/status', self.on_gesture_status, 10
        )
        self.timer = self.create_timer(0.02, self.tick)

    def on_gesture_status(self, msg):
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        now = time.time()
        st = data.get('state')
        with self.lock:
            self.gesture_status = data
            self.gesture_time = now
            if st == 'RUNNING' and self.last_gs_state == 'STOPPED':
                self.paused = False
            self.last_gs_state = st

    def set_cmd(self, v, w):
        now = time.time()
        with self.lock:
            self.v = float(v)
            self.w = float(w)
            self.last_cmd_time = now
            if abs(self.v) > 1e-6 or abs(self.w) > 1e-6:
                self.paused = False

    def stop_cmd(self):
        now = time.time()
        with self.lock:
            self.v = 0.0
            self.w = 0.0
            self.last_cmd_time = now
            self.paused = True

    def reset_cmd(self):
        with self.lock:
            self.v = 0.0
            self.w = 0.0
            self.last_cmd_time = 0.0
            self.paused = False
            self.was_manual = False
            self.release_time = 0.0

    def tick(self):
        now = time.time()
        with self.lock:
            if now - self.last_cmd_time > WATCHDOG:
                self.v = 0.0
                self.w = 0.0

            manual_active = (
                now - self.last_cmd_time <= WATCHDOG
                and (abs(self.v) > 1e-6 or abs(self.w) > 1e-6)
            )
            gesture_fresh = (
                self.gesture_time > 0.0
                and now - self.gesture_time <= GESTURE_TIMEOUT
            )
            g = self.gesture_status if gesture_fresh else {}
            g_running = (
                g.get('state') == 'RUNNING'
                and gesture_fresh
            )

            if manual_active:
                self.was_manual = True
                self.release_time = now
                v = self.v
                w = self.w
                source = 'manual'
            else:
                if self.was_manual:
                    self.release_time = now
                    self.was_manual = False
                if (g_running and not self.paused
                        and (now - self.release_time) >= HAND_BACK_DELAY):
                    try:
                        speed = float(g.get('linear', GESTURE_LINEAR))
                    except Exception:
                        speed = GESTURE_LINEAR
                    v = max(0.03, min(MAX_LINEAR, speed))
                    w = 0.0
                    source = 'gesture'
                else:
                    v = 0.0
                    w = 0.0
                    source = 'idle'

            self.last_source = source
            self.manual_override = (source == 'manual')

        msg = Vel()
        msg.x = v
        msg.y = 0.0
        msg.z = w
        self.pub.publish(msg)

    def snapshot(self):
        now = time.time()
        with self.lock:
            fresh = (
                self.gesture_time > 0.0
                and now - self.gesture_time <= GESTURE_TIMEOUT
            )
            data = dict(self.gesture_status) if fresh else {}
            data['fresh'] = fresh
            data['source'] = self.last_source
            data['manual_override'] = self.manual_override
            return data

    def publish_zero(self):
        msg = Vel()
        msg.x = 0.0
        msg.y = 0.0
        msg.z = 0.0
        for _ in range(5):
            self.pub.publish(msg)
            time.sleep(0.02)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)

        if parsed.path == '/':
            data = HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == '/gesture_status':
            data = json.dumps(NODE.snapshot(), ensure_ascii=True).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == '/stop':
            try:
                NODE.stop_cmd()
            except Exception:
                pass
            body = b'ok'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == '/reset':
            try:
                NODE.reset_cmd()
            except Exception:
                pass
            body = b'ok'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == '/cmd':
            qs = parse_qs(parsed.query)
            try:
                v = float(qs.get('v', ['0'])[0])
                w = float(qs.get('w', ['0'])[0])
                v = max(-MAX_LINEAR, min(MAX_LINEAR, v))
                w = max(-MAX_TURN, min(MAX_TURN, w))
                NODE.set_cmd(v, w)
            except Exception:
                pass
            body = b'ok'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt, *args):
        pass

def host_label():
    """Hostname for the startup banner, never a raw IP address."""
    name = socket.gethostname().strip()
    if not name:
        return 'localhost'
    return name if '.' in name else name + '.local'


def main():
    global NODE
    rclpy.init()
    NODE = TeleopNode()

    httpd = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    httpd.daemon_threads = True
    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()

    print('========== WEB WASD teleop ==========')
    print('Open in browser: http://%s:%d/' % (host_label(), PORT))
    print('If .local does not resolve, run `hostname -I` for the address.')
    print('Keep this terminal running. Ctrl+C to quit.')
    print('Gesture status: /gesture/status -> /gesture_status')
    print('This node is the only publisher of /vel_to_car.')
    print('=====================================')

    try:
        rclpy.spin(NODE)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            NODE.publish_zero()
        except Exception:
            pass
        httpd.shutdown()
        httpd.server_close()
        NODE.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass
        print('\nweb teleop stopped, zero speed sent')

if __name__ == '__main__':
    main()
