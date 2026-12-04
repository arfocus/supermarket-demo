# Isaac Sim 5.1 image for the supermarket scene: headless RTX rendering, WebRTC
# livestream, and the VS Code remote-scripting socket.
#
# Built on NVIDIA's published Isaac Sim container, which already ships the
# EGL/Vulkan vendor configuration and the cache directory structure that
# headless rendering wants. ROS 2 needs no install here: isaacsim.ros2.bridge
# carries its own Jazzy libraries (scripts/run_sim.sh puts them on the path).
ARG ISAAC_SIM_VERSION=5.1.0
FROM nvcr.io/nvidia/isaac-sim:${ISAAC_SIM_VERSION}

# The Isaac Sim image ships a default non-root USER (`isaac-sim`); apt needs root.
USER root

ARG DEBIAN_FRONTEND=noninteractive
ARG USERNAME=isaac-sim
# Group id of the user on the host. See the group-remap step below. Override on
# a host whose user is not gid 1000: --build-arg HOST_GID=$(id -g).
ARG HOST_GID=1000

ENV LANG=en_US.UTF-8 \
    LC_ALL=en_US.UTF-8 \
    ACCEPT_EULA=Y \
    PRIVACY_CONSENT=Y \
    OMNI_KIT_ACCEPT_EULA=YES \
    ISAAC_SIM_PATH=/isaac-sim \
    ISAAC_SIM_EXE=/isaac-sim/isaac-sim.sh

RUN apt-get update && apt-get install -y --no-install-recommends \
        locales curl ca-certificates gnupg2 lsb-release \
        sudo git git-lfs unzip vim less procps iproute2 net-tools \
        python3-pip python3-yaml \
    && locale-gen en_US en_US.UTF-8 \
    && update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 \
    && rm -rf /var/lib/apt/lists/*

# Node.js 22, so the WebRTC frontend and the Playwright suite can also be run
# from inside the devcontainer (compose runs them in their own images).
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Passwordless sudo for the devcontainer user.
RUN echo "${USERNAME} ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-${USERNAME}" \
    && chmod 0440 "/etc/sudoers.d/90-${USERNAME}"

# Make the bind-mounted workspace writable, without rewriting the install.
#
# The obvious move -- remap this user to the host's uid and `chown -R /isaac-sim`
# -- is a trap. /isaac-sim is both the Isaac Sim install and this user's HOME, so
# a recursive chown copies all ~15 GB of it into a new image layer: the image
# doubles and the build fills the disk.
#
# So leave the uid alone (the sim keeps owner access to its own install for
# free) and change only the *primary group*, to the host user's gid. The host's
# project directory is group-writable by that group, so this is enough to work
# in the bind mount, and files created there land in a group the host user can
# write back. `umask 002` below keeps the group-write bit on new files.
#
# The gid is edited straight into /etc/passwd rather than set with
# `usermod -g`, because usermod re-owns the user's home tree when the primary
# group changes -- which is the same 15 GB copy-up by another name. Measured on
# this image: `usermod -g` touches 62,670 paths, the edit below touches six.
#
# The original group is kept as a supplementary one so any group-permissioned
# file inside /isaac-sim stays reachable.
RUN set -eux; \
    orig_gid="$(id -g "${USERNAME}")"; \
    if ! getent group "${HOST_GID}" > /dev/null 2>&1; then \
        groupadd -g "${HOST_GID}" hostuser; \
    fi; \
    if [ "${orig_gid}" != "${HOST_GID}" ]; then \
        sed -i -E "s|^(${USERNAME}:[^:]*:[^:]*:)[^:]*:|\1${HOST_GID}:|" /etc/passwd; \
        usermod -aG "${orig_gid}" "${USERNAME}"; \
    fi; \
    test "$(id -g "${USERNAME}")" = "${HOST_GID}"

# Pre-create every cache/log/data directory the simulator writes to, including
# the ones compose mounts named volumes onto.
#
# None of these exist in the base image. Docker creates a missing mount point as
# root:root -- which this container is not -- and Isaac Sim writes cache trees of
# its own (`.cache/warp`) beside them. Anything left root-owned fails with
# `PermissionError: [Errno 13] .../.cache/warp` and the sim then recompiles that
# cache on every single start: minutes of wasted work per run, reported only as
# one line buried in the startup log.
#
# Every level is listed explicitly, and chowned one directory at a time. GNU
# `install -d -o` applies the ownership only to the LAST component of a path, so
# `install -d -o user /isaac-sim/.cache/ov` leaves `/isaac-sim/.cache` root-owned
# -- which is exactly the bug above. Each chown here is a single directory, so
# none of this copies up any real data.
RUN set -eux; \
    for d in \
        /isaac-sim/kit/cache \
        /isaac-sim/.cache \
        /isaac-sim/.cache/ov \
        /isaac-sim/.cache/pip \
        /isaac-sim/.cache/warp \
        /isaac-sim/.cache/nvidia \
        /isaac-sim/.cache/nvidia/GLCache \
        /isaac-sim/.nv \
        /isaac-sim/.nv/ComputeCache \
        /isaac-sim/.nvidia-omniverse \
        /isaac-sim/.nvidia-omniverse/logs \
        /isaac-sim/.local \
        /isaac-sim/.local/share \
        /isaac-sim/.local/share/ov \
        /isaac-sim/.local/share/ov/data \
        /isaac-sim/.local/share/ov/documents \
    ; do \
        mkdir -p "$d"; \
        chown "${USERNAME}:${HOST_GID}" "$d"; \
    done

RUN printf '#!/bin/sh\nexec /isaac-sim/python.sh "$@"\n' > /usr/local/bin/isaac-python \
    && chmod 0755 /usr/local/bin/isaac-python

USER ${USERNAME}

RUN echo 'umask 002' >> ~/.bashrc \
    && echo 'alias isaac-python=/isaac-sim/python.sh' >> ~/.bashrc \
    && echo 'alias runapp=/isaac-sim/isaac-sim.sh' >> ~/.bashrc
