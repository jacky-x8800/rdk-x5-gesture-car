"""Camera pipeline for the gesture car.

Starts the USB camera and the MJPEG streaming server. No image rotation is
included: the reference build assumes the camera is mounted upright.

If your camera happens to be mounted upside down, either rotate the image with
an extra node of your own, or simply fix the mount. Do not add a rotation step
by default, otherwise everyone who mounts the camera the right way ends up with
an inverted picture and gestures that feel sideways.

Usage:
  ros2 launch camera_640.launch.py
"""

from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    usb_cam = Node(
        package='usb_cam',
        executable='usb_cam_node_exe',
        name='usb_cam',
        output='screen',
        parameters=[{
            'video_device': '/dev/video0',
            'image_width': 640,
            'image_height': 480,
            'pixel_format': 'mjpeg2rgb',
            'framerate': 30.0,
        }],
    )

    web_video_server = Node(
        package='web_video_server',
        executable='web_video_server',
        name='web_video_server',
        output='screen',
        parameters=[{
            'port': 8080,
        }],
    )

    return LaunchDescription([
        usb_cam,
        web_video_server,
    ])