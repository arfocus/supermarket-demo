"""Record everything a Foxglove bridge serves into an MCAP file.

Usage: record_bridge_mcap.py <ws url> <out.mcap> <max seconds> [exclude regex]

Subscribes to every channel the bridge advertises (including ones that appear
later) and writes each message exactly as the bridge sent it: the CDR payload,
with the bridge's own ros2msg schema. log_time is the local receive time;
publish_time is the bridge's timestamp. Stops after <max seconds> or SIGTERM
and finishes the file cleanly.
"""
import asyncio
import json
import re
import signal
import struct
import sys
import time

import websockets
from mcap.writer import CompressionType, Writer

URL, OUT, MAX_S = sys.argv[1], sys.argv[2], float(sys.argv[3])
EXCLUDE = re.compile(sys.argv[4]) if len(sys.argv) > 4 else re.compile(r"^/foxglove_bridge/")
stop = asyncio.Event()


async def main():
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stop.set)
    loop.add_signal_handler(signal.SIGINT, stop.set)
    f = open(OUT, "wb")
    w = Writer(f, compression=CompressionType.ZSTD)
    w.start(profile="ros2", library="store-bridge-recorder")
    schemas, channels, by_sub, counts = {}, {}, {}, {}
    next_sub = 1
    async with websockets.connect(URL, subprotocols=["foxglove.sdk.v1", "foxglove.websocket.v1"],
                                  max_size=None, ping_interval=None) as ws:
        t0 = time.monotonic()
        last_report = t0
        while not stop.is_set() and time.monotonic() - t0 < MAX_S:
            try:
                m = await asyncio.wait_for(ws.recv(), 1.0)
            except asyncio.TimeoutError:
                continue
            if isinstance(m, str):
                msg = json.loads(m)
                if msg.get("op") != "advertise":
                    continue
                subs = []
                for ch in msg["channels"]:
                    topic = ch["topic"]
                    if EXCLUDE.search(topic) or topic in channels:
                        continue
                    key = (ch["schemaName"], ch.get("schemaEncoding", "ros2msg"))
                    if key not in schemas:
                        schemas[key] = w.register_schema(name=key[0], encoding=key[1], data=ch.get("schema", "").encode())
                    cid = w.register_channel(topic=topic, message_encoding=ch["encoding"], schema_id=schemas[key])
                    channels[topic] = cid
                    by_sub[next_sub] = (cid, topic)
                    counts[topic] = 0
                    subs.append({"id": next_sub, "channelId": ch["id"]})
                    next_sub += 1
                if subs:
                    await ws.send(json.dumps({"op": "subscribe", "subscriptions": subs}))
            elif m[0] == 1:
                sub_id, stamp = struct.unpack_from("<IQ", m, 1)
                cid, topic = by_sub[sub_id]
                counts[topic] += 1
                w.add_message(channel_id=cid, log_time=time.time_ns(), publish_time=stamp, data=m[13:],
                              sequence=counts[topic])
            if time.monotonic() - last_report > 60:
                last_report = time.monotonic()
                print(f"[rec] {time.monotonic() - t0:.0f} s, {sum(counts.values())} messages, "
                      f"{f.tell() / 1e6:.0f} MB", flush=True)
    w.finish()
    f.close()
    print(f"[rec] done: {sum(counts.values())} messages on {len(counts)} topics -> {OUT}", flush=True)
    for t in sorted(counts):
        print(f"[rec]   {t}: {counts[t]}", flush=True)


asyncio.run(main())
