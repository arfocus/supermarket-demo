# A local foxglove_bridge plus the ROS 2 mock publisher, in one container, for testing the bridge
# source without the simulator. The twin_dashboard server code and fixtures are mounted at run time
# (see run_local_bridge.sh).
FROM ros:jazzy
RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-foxglove-bridge python3-pil python3-numpy python3-yaml fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/bin/bash", "/entrypoint.sh"]
