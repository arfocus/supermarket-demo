# SPDX-License-Identifier: Apache-2.0
"""Send Python to a running simulator over the VS Code scripting socket.

``isaacsim.code_editor.vscode`` (enabled by default in ``sim/launch_supermarket.py``)
listens on a plain TCP socket and executes whatever source it is handed *inside
the live Kit process*, then replies with JSON. That means full access to the
already-loaded stage, extensions and imported modules -- no restart, no second
SimulationApp.

This client needs nothing but the standard library: run it with any Python 3, on
any machine that can reach the socket.

Examples
--------
    # One-liner
    python3 sim/remote_client.py -c "print(len(list(__import__('omni').usd.get_context().get_stage().Traverse())))"

    # A file
    python3 sim/remote_client.py sim/snippets/list_prims.py

    # Piped
    echo 'print("hello from inside Kit")' | python3 sim/remote_client.py -
"""

from __future__ import annotations

import argparse
import json
import socket
import sys

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8226


def send_code(
    code: str,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    timeout: float = 30.0,
) -> dict:
    """Execute ``code`` in the running simulator and return its JSON reply."""
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall(code.encode("utf-8"))
        # Deliberately no shutdown(SHUT_WR) here. The extension's transport
        # closes on EOF, which races the execution task it just scheduled and
        # truncates the reply. Block on recv instead and let the server close.
        chunks: list[bytes] = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)

    raw = b"".join(chunks).decode("utf-8")
    if not raw:
        raise RuntimeError(
            f"Empty reply from {host}:{port} — is the simulator running, and was it "
            "launched without --no-remote-scripting?"
        )
    return json.loads(raw)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?", help="Python file to execute ('-' for stdin).")
    parser.add_argument("-c", "--code", help="Source to execute, inline.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    if args.code is not None:
        source = args.code
    elif args.file == "-":
        source = sys.stdin.read()
    elif args.file:
        with open(args.file) as fh:
            source = fh.read()
    else:
        parser.error("give a file, '-' for stdin, or -c/--code")

    reply = send_code(source, host=args.host, port=args.port, timeout=args.timeout)

    # The extension replies with {"status": "ok"|"error", "output": "..."} and,
    # on failure, "traceback" (a list of strings), "ename" and "evalue".
    if not isinstance(reply, dict):
        print(json.dumps(reply, indent=2))
        return 0

    output = reply.get("output") or ""
    if output:
        print(output)

    if reply.get("status") == "error":
        trace = reply.get("traceback") or []
        if isinstance(trace, list):
            trace = "".join(trace)
        print(trace or f"{reply.get('ename', 'Error')}: {reply.get('evalue', '')}", file=sys.stderr)
        return 1

    if not output:
        # A statement that printed nothing is a perfectly good result; say so
        # rather than leaving the caller wondering whether anything ran.
        print(f"[ok] no output (status={reply.get('status')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
