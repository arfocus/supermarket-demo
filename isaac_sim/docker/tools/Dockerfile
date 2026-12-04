# Python tools for the store's recordings: scripts/record_bridge_mcap.py and
# scripts/mcap_report.py (MCAP, WebSocket client, numpy, Pillow), plus ffmpeg.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && apt-get clean \
    && pip install --no-cache-dir mcap zstandard websockets numpy pillow pyyaml
