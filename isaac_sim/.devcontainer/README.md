# Devcontainer

Isaac Sim 5.1 on NVIDIA's published container image, with a user remapped to the
host's uid/gid so the bind-mounted workspace stays writable from both sides.

## Requirements

- NVIDIA GPU + recent driver
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- VS Code with the Dev Containers extension

## Open it

*Reopen in Container*. The first build pulls the ~9 GB Isaac Sim base image.

## Inside

```bash
scripts/run_sim.sh --headless     # headless + WebRTC livestream
scripts/run_sim.sh                # windowed (needs DISPLAY)
isaac-python sim/launch_supermarket.py --help
```

`isaac-python` is `/isaac-sim/python.sh`; `runapp` is the Isaac Sim launcher.

## Notes

- **`--network=host`.** WebRTC media is UDP and the simulator advertises its own
  address in ICE candidates; a NAT'd bridge network breaks that. It also means
  the forwarded-port list is documentation rather than plumbing.
- **`updateRemoteUserUID: false`, and no uid remap in the image either.**
  `/isaac-sim` is both the Isaac Sim install and the container user's home, so
  anything that re-owns that user's files — the devcontainer's own remap, a
  build-time `chown -R`, or even `usermod -g` — rewrites ~15 GB and roughly
  doubles the image. The image instead keeps its uid and edits the user's
  *primary group* into `/etc/passwd` directly, which touches six files. The
  project directory is group-writable, so that is enough to work in. On a host
  whose group is not 1000:
  ```bash
  HOST_GID=$(id -g) docker compose build isaac-sim
  ```
  Files the container creates in the workspace are owned by the image's uid but
  by *your* group, and `umask 002` keeps them group-writable.
- **Windowed mode** needs `DISPLAY` and `~/.Xauthority`, both already mounted.
  Headless + WebRTC is the path everything else in this project assumes.
