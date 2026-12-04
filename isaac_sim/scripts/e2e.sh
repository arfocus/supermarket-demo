#!/usr/bin/env bash
# Bring the stack up and run the end-to-end suite against it.
#
#   scripts/e2e.sh              # reuse a stack that is already up, or start one
#   scripts/e2e.sh --fresh      # tear down and start clean first
#   scripts/e2e.sh --keep-up    # leave the stack running afterwards
#
# Runs from the host, not from inside the devcontainer: the suite drives a real
# Google Chrome, and it connects to the simulator over the host's own network.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${REPO_DIR}"

fresh=false
keep_up=false
for arg in "$@"; do
  case "${arg}" in
    --fresh) fresh=true ;;
    --keep-up) keep_up=true ;;
    *) echo "unknown argument: ${arg}" >&2; exit 2 ;;
  esac
done

if ! command -v google-chrome > /dev/null 2>&1 && ! command -v google-chrome-stable > /dev/null 2>&1; then
  echo "error: Google Chrome not found." >&2
  echo "       The suite needs real Chrome, not Chromium: Isaac Sim streams H.264" >&2
  echo "       and the open-source builds carry no decoder for it." >&2
  exit 1
fi

if [[ "${fresh}" == true ]]; then
  echo "[e2e] tearing down any existing stack…"
  docker compose down
fi

echo "[e2e] starting the stack…"
docker compose up -d

started_here=true
cleanup() {
  if [[ "${keep_up}" == false && "${started_here}" == true ]]; then
    echo "[e2e] stopping the stack…"
    docker compose down
  fi
}
trap cleanup EXIT

echo "[e2e] waiting for the simulator to finish loading…"
# A cold run compiles RTX shaders before the first frame, so be patient here.
# The suite has its own port waits too; this one just gives a clearer message,
# and fails early if the container dies instead of waiting out the full budget.
deadline=$(( SECONDS + ${SIM_BOOT_TIMEOUT_S:-900} ))
until docker compose logs isaac-sim 2>/dev/null | grep -q "READY — simulation running"; do
  if [[ "$(docker compose ps -q isaac-sim | wc -l)" -eq 0 ]] \
     || [[ "$(docker inspect -f '{{.State.Running}}' "$(docker compose ps -q isaac-sim)" 2>/dev/null)" != "true" ]]; then
    echo "[e2e] the simulator container exited. Last 40 lines:" >&2
    docker compose logs --tail=40 isaac-sim >&2
    exit 1
  fi
  if (( SECONDS > deadline )); then
    echo "[e2e] gave up waiting for the simulator. Last 40 lines:" >&2
    docker compose logs --tail=40 isaac-sim >&2
    exit 1
  fi
  sleep 5
done
echo "[e2e] simulator is ready."

cd tests/e2e
if [[ ! -d node_modules ]]; then
  echo "[e2e] installing test dependencies…"
  npm install
fi
# Not "$@": the only arguments that reach here are this script's own flags,
# which Playwright would reject.
npx playwright test
