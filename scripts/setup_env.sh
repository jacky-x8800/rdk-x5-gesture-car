#!/usr/bin/env bash
# One-shot environment preparation for RDK X5 (aarch64, Ubuntu 22.04, ROS2 Humble).
# Run once after flashing. Safe to re-run.
#
# Root is required only for the apt and swap steps.

set -u

echo "=== 1. ROS2 Humble base ==="
if [ ! -f /opt/ros/humble/setup.bash ]; then
    echo "ROS2 Humble not found. Install it first, see docs/hardware.md."
else
    echo "OK   /opt/ros/humble/setup.bash exists"
fi

echo
echo "=== 2. apt packages needed by edge_impulse_linux ==="
sudo apt-get install -y \
    python3-pyaudio python3-six portaudio19-dev libportaudio2 \
    python3-opencv python3-numpy

echo
echo "=== 3. web_video_server (port 8080 streaming) ==="
sudo apt-get install -y ros-humble-web-video-server

echo
echo "=== 4. setuptools pin ==="
# >=80 breaks colcon-core on this image, so pin below it.
python3 -m pip install --user --upgrade "setuptools>=68,<80" wheel

echo
echo "=== 5. edge_impulse_linux ==="
# --no-build-isolation is mandatory, see docs/troubleshooting.md section 4.
python3 -m pip install --user --no-build-isolation edge_impulse_linux

echo
echo "=== 6. swap ==="
if [ ! -f /swapfile ]; then
    sudo fallocate -l 2G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
    echo "OK   2G swap created"
else
    echo "SKIP /swapfile already exists"
fi
free -h

echo
echo "=== 7. shell environment ==="
if ! grep -q "ros/humble/setup.bash" ~/.bashrc; then
    cat >> ~/.bashrc << 'EOF'

# ROS2 Humble + car workspace
if [ -f /opt/ros/humble/setup.bash ]; then
  source /opt/ros/humble/setup.bash
fi
if [ -f /home/sunrise/ros_ws/install/setup.bash ]; then
  source /home/sunrise/ros_ws/install/setup.bash
fi
EOF
    echo "OK   appended to ~/.bashrc, new terminals pick it up"
else
    echo "SKIP ~/.bashrc already configured"
fi

echo
echo "=== done, verify with ==="
echo "  python3 -c \"from edge_impulse_linux.image import ImageImpulseRunner\""
echo "  echo \$ROS_DISTRO"