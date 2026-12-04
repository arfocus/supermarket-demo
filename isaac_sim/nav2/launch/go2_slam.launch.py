# SPDX-License-Identifier: Apache-2.0
"""RTAB-Map SLAM for one store robot, in that robot's namespace.

RTAB-Map maps from the robot's lidar cloud and its leg odometry on TF
(<ns>/odom -> <ns>/base_link), and publishes map -> <ns>/odom on /tf and the
occupancy grid on <ns>/map. The database is deleted at start, so every run maps
the store from nothing.

The cloud reaches RTAB-Map through nav2/tools/cloud_restamp.py, which moves
each <ns>/lidar/points stamp forward by stamp_offset (one render frame) onto
<ns>/lidar/points_restamped, so TF at the stamp gives the pose the scan was
taken from.
"""

import os

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, GroupAction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, PushRosNamespace

RESTAMP = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "tools", "cloud_restamp.py")


def generate_launch_description():
    namespace = LaunchConfiguration("namespace")
    params = LaunchConfiguration("params_file")
    return LaunchDescription([
        DeclareLaunchArgument("namespace", default_value="go2_01"),
        DeclareLaunchArgument("params_file"),
        # Seconds between a cloud's stamp and the pose it was taken from: 1 / ros.render_hz.
        DeclareLaunchArgument("stamp_offset", default_value="0.1"),
        ExecuteProcess(cmd=["python3", RESTAMP, "--ros-args", "-r", ["__ns:=/", namespace],
                            "-p", ["stamp_offset:=", LaunchConfiguration("stamp_offset")],
                            "-p", "use_sim_time:=true"], output="screen"),
        GroupAction([
            PushRosNamespace(namespace),
            Node(package="rtabmap_slam", executable="rtabmap", name="rtabmap", output="screen",
                 parameters=[params], remappings=[("scan_cloud", "lidar/points_restamped")], arguments=["-d"]),
        ]),
    ])
