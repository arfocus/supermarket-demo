#!/usr/bin/env bash
# Launch the supermarket scene in Isaac Sim (builds the stage, then serves it).
#
# Usage:
#   scripts/run_sim.sh                 # windowed (needs a local display + GPU)
#   scripts/run_sim.sh --headless      # headless + WebRTC livestream
#   scripts/run_sim.sh --headless --no-ui   # stream the viewport without the UI
#
# Any extra arguments are forwarded to sim/launch_supermarket.py.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# --- ROS 2 -----------------------------------------------------------------
# No ROS install in the image: isaacsim.ros2.bridge loads the Jazzy libraries it
# ships with, which must be on LD_LIBRARY_PATH before the process starts.
# Discovery is Fast DDS over the LAN (UDP multicast, host networking); the
# domain id keeps this graph apart from other ROS 2 graphs on the network.
export ROS_DISTRO="${ROS_DISTRO:-jazzy}"
export RMW_IMPLEMENTATION="${RMW_IMPLEMENTATION:-rmw_fastrtps_cpp}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-78}"
export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-SUBNET}"
ROS_LIB_DIR="${ISAAC_SIM_PATH:-/isaac-sim}/exts/isaacsim.ros2.bridge/${ROS_DISTRO}/lib"
if [[ -d "${ROS_LIB_DIR}" && ":${LD_LIBRARY_PATH:-}:" != *":${ROS_LIB_DIR}:"* ]]; then
  export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+${LD_LIBRARY_PATH}:}${ROS_LIB_DIR}"
fi
ISAAC_PYTHON="${ISAAC_SIM_PATH:-/isaac-sim}/python.sh"

if [[ ! -x "${ISAAC_PYTHON}" ]]; then
  echo "error: Isaac Sim python.sh not found at ${ISAAC_PYTHON}" >&2
  echo "       Set ISAAC_SIM_PATH or run inside the devcontainer." >&2
  exit 1
fi

# --- WebRTC livestream endpoint ----------------------------------------------
# Isaac Sim puts publicEndpointAddress into the ICE candidates it offers the
# browser. Left at its default it advertises 127.0.0.1, which is correct only
# when the browser runs on the GPU host itself. From any other machine the
# failure is quiet rather than obvious: signaling connects, the client asks for
# a session, and then nothing arrives --
#
#   Session start failed with error: "No offer is received from remote."
#
# with no matching error on the simulator side, because as far as it is
# concerned it answered to the address it was told to use.
#
# The ports have to agree with the client too. ../webrtc/src/config.ts defaults to
# signaling 49100 / media 47998, so pin both: `port` is signaling, and
# `fixedHostPort` holds the media port steady instead of letting it float to
# whatever is free.
livestream_host_arg() {
  local host="${ISAAC_LIVESTREAM_HOST:-}"
  if [[ -z "${host}" ]]; then
    # No explicit host: use the source address the kernel picks for off-host
    # traffic, i.e. this machine's LAN IP. Connecting a UDP socket sends no
    # packets, it only resolves the route. `hostname -I` is the fallback, but it
    # lists docker bridge addresses too and only positionally.
    host="$(python3 -c 'import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    s.connect(("1.1.1.1", 80))
    print(s.getsockname()[0])
finally:
    s.close()' 2>/dev/null || true)"
    if [[ ! "${host}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ || "${host}" == 127.* ]]; then
      host="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    fi
    if [[ ! "${host}" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ || "${host}" == 127.* ]]; then
      echo "[run_sim] could not determine this host's IP; the livestream will" >&2
      echo "          only be viewable from the GPU host itself. Set" >&2
      echo "          ISAAC_LIVESTREAM_HOST to fix a remote client." >&2
      return 0
    fi
    echo "[run_sim] ISAAC_LIVESTREAM_HOST unset, using detected IP ${host}." >&2
  fi
  echo "--/app/livestream/publicEndpointAddress=${host}"
}

LIVESTREAM_ARGS=()
headless=false
no_livestream=false
for arg in "$@"; do
  case "${arg}" in
    --headless) headless=true ;;
    --no-livestream) no_livestream=true ;;
  esac
done

if [[ "${headless}" == true && "${no_livestream}" == false ]]; then
  # Anything the caller set explicitly wins: these are appended after "$@", and
  # a second copy of a setting would override the caller's own value.
  if [[ "$*" != *"/app/livestream/port="* ]]; then
    LIVESTREAM_ARGS+=( "--/app/livestream/port=${ISAAC_SIGNAL_PORT:-49100}" )
  fi
  if [[ "$*" != *"/app/livestream/fixedHostPort="* ]]; then
    LIVESTREAM_ARGS+=( "--/app/livestream/fixedHostPort=${ISAAC_MEDIA_PORT:-47998}" )
  fi
  if [[ "$*" != *"/app/livestream/publicEndpointAddress="* ]]; then
    host_arg="$(livestream_host_arg)"
    if [[ -n "${host_arg}" ]]; then
      LIVESTREAM_ARGS+=( "${host_arg}" )
    fi
  fi
  if (( ${#LIVESTREAM_ARGS[@]} )); then
    echo "[run_sim] livestream settings: ${LIVESTREAM_ARGS[*]}"
  fi
fi

# --- Interface vs viewport-only -----------------------------------------------
# ISAAC_SIM_UI is the compose-level toggle for whether the stream carries the
# Isaac Sim interface. An explicit --ui/--no-ui on the command line always wins,
# so this only fills in a default.
UI_ARGS=()
if [[ "$*" != *"--ui"* && "$*" != *"--no-ui"* && "$*" != *"--experience"* ]]; then
  case "${ISAAC_SIM_UI:-}" in
    0|false|no|off)  UI_ARGS+=( "--no-ui" ) ;;
    1|true|yes|on)   UI_ARGS+=( "--ui" ) ;;
    "")              ;;  # leave launch_supermarket.py's own default alone
    *)
      echo "[run_sim] ignoring unrecognised ISAAC_SIM_UI='${ISAAC_SIM_UI}'" >&2
      ;;
  esac
fi

# launch_supermarket.py parses with parse_known_args, and SimulationApp forwards
# whatever is left of argv straight to the kit app, which is how these
# --/app/... settings reach the livestream extension.
exec "${ISAAC_PYTHON}" "${REPO_DIR}/sim/launch_supermarket.py" "$@" \
  ${UI_ARGS[@]+"${UI_ARGS[@]}"} \
  ${LIVESTREAM_ARGS[@]+"${LIVESTREAM_ARGS[@]}"}
