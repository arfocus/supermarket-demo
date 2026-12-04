# SPDX-License-Identifier: Apache-2.0
"""OmniGraph action graphs that publish rendered sensors over ROS 2. Runs inside Kit.

Each camera or lidar gets one graph: a render product on its prim, and an
isaacsim.ros2.bridge helper that publishes it, stamped with simulation time.
Graphs fire on every rendered frame (ros.render_hz); frameSkipCount drops
frames so each sensor publishes at its own configured rate.

  camera  sensor_msgs/Image (rgb8) on <base>/image_raw, CameraInfo on <base>/camera_info
  lidar   sensor_msgs/PointCloud2 of one full revolution, in the lidar prim's frame

The graphs live in the open stage in memory only. The launcher never saves
the stage after adding them, so the USD files stay free of them.
"""

from __future__ import annotations

import omni.graph.core as og

from .layout import Layout


def _skip(render_hz: float, hz: float) -> int:
    return max(0, int(round(render_hz / float(hz))) - 1)


def clock_graph(path: str = "/World/ROS/Clock") -> None:
    """/clock from the simulation time, once per rendered frame."""
    keys = og.Controller.Keys
    og.Controller.edit(
        {"graph_path": path, "evaluator_name": "execution"},
        {
            keys.CREATE_NODES: [
                ("OnPlaybackTick", "omni.graph.action.OnPlaybackTick"),
                ("ROS2Context", "isaacsim.ros2.bridge.ROS2Context"),
                ("ReadSimTime", "isaacsim.core.nodes.IsaacReadSimulationTime"),
                ("PublishClock", "isaacsim.ros2.bridge.ROS2PublishClock"),
            ],
            keys.SET_VALUES: [("ReadSimTime.inputs:resetOnStop", True), ("PublishClock.inputs:topicName", "/clock")],
            keys.CONNECT: [
                ("OnPlaybackTick.outputs:tick", "PublishClock.inputs:execIn"),
                ("ReadSimTime.outputs:simulationTime", "PublishClock.inputs:timeStamp"),
                ("ROS2Context.outputs:context", "PublishClock.inputs:context"),
            ],
        },
    )


def camera_graph(path: str, camera_prim: str, width: int, height: int, image_topic: str, info_topic: str,
                 frame_id: str, skip: int) -> None:
    keys = og.Controller.Keys
    og.Controller.edit(
        {"graph_path": path, "evaluator_name": "execution"},
        {
            keys.CREATE_NODES: [
                ("OnPlaybackTick", "omni.graph.action.OnPlaybackTick"),
                ("ROS2Context", "isaacsim.ros2.bridge.ROS2Context"),
                ("RenderProduct", "isaacsim.core.nodes.IsaacCreateRenderProduct"),
                ("PublishRGB", "isaacsim.ros2.bridge.ROS2CameraHelper"),
                ("PublishInfo", "isaacsim.ros2.bridge.ROS2CameraInfoHelper"),
            ],
            keys.SET_VALUES: [
                ("RenderProduct.inputs:cameraPrim", camera_prim),
                ("RenderProduct.inputs:width", width),
                ("RenderProduct.inputs:height", height),
                ("PublishRGB.inputs:topicName", image_topic),
                ("PublishRGB.inputs:type", "rgb"),
                ("PublishRGB.inputs:frameId", frame_id),
                ("PublishRGB.inputs:frameSkipCount", skip),
                ("PublishRGB.inputs:resetSimulationTimeOnStop", True),
                ("PublishInfo.inputs:topicName", info_topic),
                ("PublishInfo.inputs:frameId", frame_id),
                ("PublishInfo.inputs:frameSkipCount", skip),
                ("PublishInfo.inputs:resetSimulationTimeOnStop", True),
            ],
            keys.CONNECT: [
                ("OnPlaybackTick.outputs:tick", "RenderProduct.inputs:execIn"),
                ("RenderProduct.outputs:execOut", "PublishRGB.inputs:execIn"),
                ("RenderProduct.outputs:execOut", "PublishInfo.inputs:execIn"),
                ("RenderProduct.outputs:renderProductPath", "PublishRGB.inputs:renderProductPath"),
                ("RenderProduct.outputs:renderProductPath", "PublishInfo.inputs:renderProductPath"),
                ("ROS2Context.outputs:context", "PublishRGB.inputs:context"),
                ("ROS2Context.outputs:context", "PublishInfo.inputs:context"),
            ],
        },
    )


def lidar_graph(path: str, lidar_prim: str, topic: str, frame_id: str, skip: int) -> None:
    keys = og.Controller.Keys
    og.Controller.edit(
        {"graph_path": path, "evaluator_name": "execution"},
        {
            keys.CREATE_NODES: [
                ("OnPlaybackTick", "omni.graph.action.OnPlaybackTick"),
                ("ROS2Context", "isaacsim.ros2.bridge.ROS2Context"),
                ("RenderProduct", "isaacsim.core.nodes.IsaacCreateRenderProduct"),
                ("PublishCloud", "isaacsim.ros2.bridge.ROS2RtxLidarHelper"),
            ],
            keys.SET_VALUES: [
                ("RenderProduct.inputs:cameraPrim", lidar_prim),
                ("PublishCloud.inputs:topicName", topic),
                ("PublishCloud.inputs:type", "point_cloud"),
                ("PublishCloud.inputs:frameId", frame_id),
                ("PublishCloud.inputs:fullScan", True),
                ("PublishCloud.inputs:frameSkipCount", skip),
                ("PublishCloud.inputs:resetSimulationTimeOnStop", True),
            ],
            keys.CONNECT: [
                ("OnPlaybackTick.outputs:tick", "RenderProduct.inputs:execIn"),
                ("RenderProduct.outputs:execOut", "PublishCloud.inputs:execIn"),
                ("RenderProduct.outputs:renderProductPath", "PublishCloud.inputs:renderProductPath"),
                ("ROS2Context.outputs:context", "PublishCloud.inputs:context"),
            ],
        },
    )


def build_all(layout: Layout) -> list[str]:
    """Graphs for every CCTV camera and every robot camera and lidar. Returns the topics."""
    cfg = layout.cfg
    render_hz = float(cfg["ros"]["render_hz"])
    prefix = cfg["ros"]["topic_prefix"].rstrip("/")
    topics = []
    cctv_skip = _skip(render_hz, cfg["ros"]["publish_hz"])
    for c in layout.cameras:
        base = f"{prefix}/{c.cam_id}"
        camera_graph(f"/World/ROS/CCTV_{c.cam_id}", f"/World/CCTV/{c.cam_id}/Camera", c.width, c.height,
                     f"{base}/image_raw", f"{base}/camera_info", f"{c.cam_id}_optical", cctv_skip)
        topics.append(f"{base}/image_raw")
    for r in layout.robots:
        for s in r["sensors"]:
            name = f"/World/ROS/{r['namespace']}_{s['id']}"
            if s["type"] == "camera":
                camera_graph(name, s["prim_path"], s["width"], s["height"], s["topic"], s["camera_info_topic"],
                             s["frame_id"], _skip(render_hz, s["hz"]))
                topics.append(s["topic"])
            elif s["type"] == "lidar":
                lidar_graph(name, s["prim_path"], s["topic"], s["frame_id"], _skip(render_hz, s["hz"]))
                topics.append(s["topic"])
    return topics
