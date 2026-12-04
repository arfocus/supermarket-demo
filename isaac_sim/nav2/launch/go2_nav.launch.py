# SPDX-License-Identifier: Apache-2.0
"""Nav2 for one store robot, every node in that robot's namespace.

The node list is Nav2's navigation_launch.py (Jazzy) without route_server and
docking_server, which the store does not use, and without its /tf -> <ns>/tf
remapping: the simulator, RTAB-Map, the explorer and every viewer share the
global /tf and /tf_static, where all frames carry the robot's prefix.

map_source:
  static  a map_server in the namespace serves the store map on <ns>/map
  slam    RTAB-Map (go2_slam.launch.py) publishes <ns>/map; no map_server runs
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node, PushRosNamespace

NAV_NODES = [
    ("nav2_controller", "controller_server", [("cmd_vel", "cmd_vel_nav")]),
    ("nav2_smoother", "smoother_server", []),
    ("nav2_planner", "planner_server", []),
    ("nav2_behaviors", "behavior_server", [("cmd_vel", "cmd_vel_nav")]),
    ("nav2_velocity_smoother", "velocity_smoother", [("cmd_vel", "cmd_vel_nav")]),
    ("nav2_collision_monitor", "collision_monitor", []),
    ("nav2_bt_navigator", "bt_navigator", []),
    ("nav2_waypoint_follower", "waypoint_follower", []),
]


def generate_launch_description():
    namespace = LaunchConfiguration("namespace")
    params = LaunchConfiguration("params_file")
    map_yaml = LaunchConfiguration("map")
    map_source = LaunchConfiguration("map_source")
    static_map = IfCondition(PythonExpression(["'", map_source, "' == 'static'"]))
    nodes = [Node(package=pkg, executable=exe, name=exe, output="screen", parameters=[params], remappings=remaps)
             for pkg, exe, remaps in NAV_NODES]
    return LaunchDescription([
        DeclareLaunchArgument("namespace", default_value="go2_01"),
        DeclareLaunchArgument("params_file"),
        DeclareLaunchArgument("map", default_value=""),
        DeclareLaunchArgument("map_source", default_value="slam"),
        GroupAction([
            PushRosNamespace(namespace),
            Node(package="nav2_map_server", executable="map_server", name="map_server", output="screen",
                 parameters=[params, {"yaml_filename": map_yaml}], condition=static_map),
            Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_map",
                 output="screen", condition=static_map,
                 parameters=[{"use_sim_time": True, "autostart": True, "node_names": ["map_server"],
                              "bond_timeout": 0.0}]),
            *nodes,
            Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                 name="lifecycle_manager_navigation", output="screen",
                 parameters=[{"use_sim_time": True, "autostart": True, "bond_timeout": 0.0,
                              "node_names": [exe for _, exe, _ in NAV_NODES]}]),
        ]),
    ])
