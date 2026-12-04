import { expect, test } from '@playwright/test';
import { SCRIPTING_PORT, SIM_HOST, sendCode, waitForPort } from './wait-for-sim';

/**
 * The base container also exposes Isaac Sim's VS Code scripting interface
 * (`isaacsim.code_editor.vscode`): a TCP socket that executes Python inside the
 * live Kit process. These tests talk to it directly — no browser involved.
 */
test.describe('Isaac Sim remote scripting socket', () => {
  test.beforeAll(async () => {
    await waitForPort(
      SIM_HOST,
      SCRIPTING_PORT,
      Number(process.env.E2E_SIM_BOOT_TIMEOUT_MS ?? 10 * 60 * 1000),
      `Isaac Sim remote scripting ${SIM_HOST}:${SCRIPTING_PORT}`,
    );
  });

  test('executes Python inside the running simulator', async () => {
    const reply = await sendCode('print("hello from inside kit")');
    expect(reply, 'empty reply from the scripting socket').not.toEqual('');
    expect(reply).toContain('hello from inside kit');
  });

  test('sees the live stage built by sim/launch_supermarket.py', async () => {
    const reply = await sendCode(`
import omni.usd
stage = omni.usd.get_context().get_stage()
paths = [p.GetPath().pathString for p in stage.Traverse()]
print("PRODUCTS:", any(p.startswith("/World/Products/A1/") for p in paths))
print("CCTV:", any(p.startswith("/World/CCTV/") for p in paths))
`);
    expect(reply).toContain('PRODUCTS: True');
    expect(reply).toContain('CCTV: True');
  });

  test('is attached to a simulation that is actually stepping', async () => {
    // A loaded-but-frozen Kit process answers every query above just as happily
    // as a running one. The timeline clock is the thing that separates them.
    const readClock = `
import omni.timeline
print("T:", omni.timeline.get_timeline_interface().get_current_time())
`;
    const timeOf = (reply: string) => {
      const match = reply.match(/T:\s*(-?[\d.eE+]+)/);
      expect(match, `no timeline reading in reply: ${reply}`).not.toBeNull();
      return Number(match![1]);
    };

    const first = timeOf(await sendCode(readClock));
    await new Promise((resolve) => setTimeout(resolve, 3_000));
    const second = timeOf(await sendCode(readClock));

    expect(second, `timeline did not advance (${first} -> ${second})`).toBeGreaterThan(first);
  });

  test('can change the live stage', async () => {
    // Deliberately a plain Xform rather than a nudge to a dynamic body: a
    // cube is a rigid body, so PhysX would overwrite a transform written from
    // here on the very next step and the assertion would race the simulation.
    const path = `/World/E2EProbe_${Date.now()}`;

    const created = await sendCode(`
import omni.usd
from pxr import UsdGeom
stage = omni.usd.get_context().get_stage()
UsdGeom.Xform.Define(stage, "${path}")
print("CREATED:", bool(stage.GetPrimAtPath("${path}")))
`);
    expect(created).toContain('CREATED: True');

    // Visible through a second, independent connection — so it is real stage
    // state, not something scoped to one execution.
    const seen = await sendCode(`
import omni.usd
stage = omni.usd.get_context().get_stage()
print("SEEN:", bool(stage.GetPrimAtPath("${path}")))
`);
    expect(seen).toContain('SEEN: True');

    await sendCode(`
import omni.usd
omni.usd.get_context().get_stage().RemovePrim("${path}")
`);
  });
});
