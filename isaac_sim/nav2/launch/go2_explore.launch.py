# SPDX-License-Identifier: Apache-2.0
"""Frontier exploration for one store robot, in that robot's namespace.

explore_lite reads the live SLAM map (<ns>/map), picks the most promising
frontier between known free space and unknown space, and sends it to Nav2 as
a NavigateToPose goal (<ns>/navigate_to_pose), until no frontier is left; it
then returns the robot to where it started.
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, PushRosNamespace


def generate_launch_description():
    namespace = LaunchConfiguration("namespace")
    params = LaunchConfiguration("params_file")
    return LaunchDescription([
        DeclareLaunchArgument("namespace", default_value="go2_01"),
        DeclareLaunchArgument("params_file"),
        GroupAction([
            PushRosNamespace(namespace),
            Node(package="explore_lite", executable="explore", name="explore", output="screen", parameters=[params]),
        ]),
    ])
