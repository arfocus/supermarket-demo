# Remote scripting (the VS Code interface)

`isaacsim.code_editor.vscode` is enabled by default by `sim/launch_supermarket.py`. It
opens a plain TCP socket that executes whatever Python source it is handed
**inside the running Kit process**, then replies with JSON. The code runs with
full access to the already-loaded stage, extensions and imported modules, so you
can reshape a running simulation without restarting it.

Default bind: `127.0.0.1:8226`. The container uses host networking, so that is
reachable from the host as-is. `--remote-scripting-host 0.0.0.0` exposes it to
the LAN — only do that on a network you trust, because the socket executes
arbitrary code with no authentication.

## From the command line

```bash
python3 sim/remote_client.py -c 'print("hi")'
python3 sim/remote_client.py path/to/snippet.py
echo 'print(1 + 1)' | python3 sim/remote_client.py -
python3 sim/remote_client.py --host 10.0.0.5 --port 8227 -c 'print("remote")'
```

`sim/remote_client.py` is pure standard library. It needs to reach the socket,
not to have Isaac Sim installed.

## From the VS Code extension

*Embedded VS Code for NVIDIA Omniverse*
(`Toni-SM.embedded-vscode-for-nvidia-omniverse`) is the client for this socket —
it runs Python in the scope of the live Omniverse application. It is already
listed in `.devcontainer/devcontainer.json`; point it at `localhost:8226` and run
a selection straight from the editor.

NVIDIA's own *Isaac Sim VS Code Edition* (`NVIDIA.isaacsim-vscode-edition`) is
listed alongside it for general Isaac Sim editing support. It is a different
thing and does not replace the one above.

## From your own code

```python
from sim.remote_client import send_code

reply = send_code('''
import omni.usd
stage = omni.usd.get_context().get_stage()
print(len(list(stage.Traverse())))
''')
```

## Two things that will bite you

**Do not half-close the socket.** After writing, a `shutdown(SHUT_WR)` makes the
extension's transport close on EOF, which races the execution task it just
scheduled and truncates the reply. Write, then read until the server closes.
Both `sim/remote_client.py` and `tests/e2e/wait-for-sim.ts` do it this way.

**Set the port before enabling the extension.** The extension reads
`/exts/isaacsim.code_editor.vscode/port` once, during its own startup, to bind.
Setting it after `enable_extension()` is silently ignored.

## Useful snippets

```python
# Reset the world / replay the timeline without relaunching
from isaacsim.core.api import World
World.instance().reset()
```

```python
# Move a prim
import omni.usd
from pxr import Gf, UsdGeom
stage = omni.usd.get_context().get_stage()
UsdGeom.XformCommonAPI(stage.GetPrimAtPath("/World/SpawnPoints/start")).SetTranslate(Gf.Vec3d(0, 0, 3))
```

If a prim's transform is driven by a runtime graph (an animation graph, a
controller), direct xformOp edits are overwritten every frame — call that
system's own setter instead.
