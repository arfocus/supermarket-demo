#!/usr/bin/env python3
"""Record topics from a foxglove_bridge WebSocket into an MCAP file.

Connects as a client with the `foxglove.sdk.v1` subprotocol, subscribes to every
advertised channel whose topic matches one of the --topic regexes, and writes
the raw CDR payloads with their ros2msg schemas. The output plays in Foxglove
and in `ros2 bag play` like a file recorded with `ros2 bag record -s mcap`.

log_time is the time this client received the message (ns since the epoch).
publish_time is the bridge's receive timestamp from the message header.

Usage:
  record_bridge.py --url ws://$SIM_HOST:8790 --out rec.mcap --duration 40 \
      --topic '^/tf$' --topic '^/go2_01/' --topic '^/store/cctv/cam0[1-8]/image_raw/compressed$'

At the end it prints the number of messages and the mean rate per topic.
"""
import argparse
import asyncio
import json
import re
import struct
import sys
import time

import websockets
from mcap.writer import Writer

SUBPROTOCOL = "foxglove.sdk.v1"
OP_MESSAGE_DATA = 0x01


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="bridge URL, e.g. ws://host:8790")
    p.add_argument("--out", required=True, help="output .mcap path")
    p.add_argument("--duration", type=float, default=30.0, help="seconds to record after subscribing")
    p.add_argument("--topic", action="append", default=[], help="regex of topics to record (repeatable)")
    p.add_argument("--wait", type=float, default=0.0,
                   help="seconds to keep retrying while the bridge is down (0 = fail at once)")
    return p.parse_args()


async def connect(url, wait_s):
    """Open the WebSocket, retrying every 5 s for up to wait_s seconds."""
    deadline = time.time() + wait_s
    while True:
        try:
            return await websockets.connect(url, subprotocols=[SUBPROTOCOL], max_size=None,
                                            open_timeout=10, ping_interval=None)
        except (OSError, asyncio.TimeoutError, websockets.exceptions.WebSocketException) as e:
            if time.time() >= deadline:
                raise SystemExit(f"bridge not reachable at {url}: {e}")
            print(f"bridge not reachable ({e}); retrying", file=sys.stderr)
            await asyncio.sleep(5)


async def record(args):
    patterns = [re.compile(t) for t in args.topic] or [re.compile(".*")]
    ws = await connect(args.url, args.wait)
    channels = {}          # bridge channel id -> advertised channel dict
    subs = {}              # subscription id -> mcap channel id
    counts = {}            # topic -> message count
    schema_ids = {}        # schema name -> mcap schema id
    next_sub = 1

    with open(args.out, "wb") as f:
        writer = Writer(f)
        writer.start(profile="ros2", library="ep1-video-record_bridge")

        # Collect advertisements for a moment before subscribing.
        t_adv = time.time() + 3.0
        while time.time() < t_adv:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=max(0.1, t_adv - time.time()))
            except asyncio.TimeoutError:
                break
            if isinstance(msg, str):
                d = json.loads(msg)
                if d.get("op") == "advertise":
                    for c in d["channels"]:
                        channels[c["id"]] = c

        wanted = [c for c in channels.values() if any(p.search(c["topic"]) for p in patterns)]
        if not wanted:
            raise SystemExit("no advertised topic matches --topic")
        sub_req = []
        for c in sorted(wanted, key=lambda c: c["topic"]):
            name = c["schemaName"]
            if name not in schema_ids:
                schema_ids[name] = writer.register_schema(
                    name=name, encoding=c.get("schemaEncoding", "ros2msg"),
                    data=c.get("schema", "").encode())
            mcap_ch = writer.register_channel(topic=c["topic"], message_encoding=c["encoding"],
                                              schema_id=schema_ids[name])
            subs[next_sub] = mcap_ch
            counts[c["topic"]] = 0
            c["_sub"] = next_sub
            sub_req.append({"id": next_sub, "channelId": c["id"]})
            next_sub += 1
        topic_of_sub = {c["_sub"]: c["topic"] for c in wanted}
        await ws.send(json.dumps({"op": "subscribe", "subscriptions": sub_req}))
        print(f"recording {len(sub_req)} topics for {args.duration:.0f} s", file=sys.stderr)

        t_end = time.time() + args.duration
        seq = 0
        while time.time() < t_end:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=max(0.1, t_end - time.time()))
            except asyncio.TimeoutError:
                break
            if isinstance(msg, str) or not msg or msg[0] != OP_MESSAGE_DATA:
                continue
            sub_id, stamp = struct.unpack_from("<IQ", msg, 1)
            if sub_id not in subs:
                continue
            writer.add_message(channel_id=subs[sub_id], log_time=time.time_ns(),
                               publish_time=stamp, data=bytes(msg[13:]), sequence=seq)
            seq += 1
            counts[topic_of_sub[sub_id]] += 1
        await ws.close()
        writer.finish()

    for topic, n in sorted(counts.items()):
        print(f"{n:6d}  {n / args.duration:6.2f} Hz  {topic}")


if __name__ == "__main__":
    asyncio.run(record(parse_args()))
