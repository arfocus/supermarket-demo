# SPDX-License-Identifier: Apache-2.0
"""Republish a robot's lidar cloud with the stamp of the pose it was taken from.

The simulator's RTX lidar publishes one full revolution per message, stamped one
render frame (1 / ros.render_hz, 0.1 s at 10 Hz) before the sensor pose its points
are expressed in. Matching recorded clouds against the leg odometry confirms the
lag: clouds line up sharpest with the odometry pose at stamp + 0.10 s. A consumer
that looks up TF at the stamp places every cloud taken while turning rotated by
the turn rate times 0.1 s.

Subscribes lidar/points, publishes lidar/points_restamped in the node's namespace
with header.stamp moved forward by the stamp_offset parameter (seconds). The
points and every other field are passed through unchanged.
"""
import rclpy
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import QoSProfile, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import PointCloud2


class CloudRestamp(Node):
    def __init__(self):
        super().__init__("cloud_restamp")
        self.offset = Duration(seconds=self.declare_parameter("stamp_offset", 0.1).value)
        # Reliable, so both reliable (RTAB-Map's default) and best-effort subscribers connect.
        self.pub = self.create_publisher(PointCloud2, "lidar/points_restamped", QoSProfile(depth=5))
        self.create_subscription(PointCloud2, "lidar/points", self.on_cloud, qos_profile_sensor_data)

    def on_cloud(self, msg: PointCloud2) -> None:
        msg.header.stamp = (Time.from_msg(msg.header.stamp) + self.offset).to_msg()
        self.pub.publish(msg)


def main():
    rclpy.init()
    rclpy.spin(CloudRestamp())


if __name__ == "__main__":
    main()
