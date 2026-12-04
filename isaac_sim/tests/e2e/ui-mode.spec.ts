import { expect, test } from '@playwright/test';
import { SCRIPTING_PORT, SIM_HOST, sendCode, waitForPort } from './wait-for-sim';

/**
 * Which mode the simulator was started in — full Isaac Sim interface, or the
 * bare viewport. Asserted through the scripting socket rather than by looking
 * at the picture, because "are there panels in this frame?" is a fragile thing
 * to assert on pixels and an exact one to ask the running process.
 *
 * Note that the viewport-only experience still *enables* plenty of UI
 * extensions (omni.kit.window.stage and friends are on in both modes) — they
 * are simply not drawn. So the mode cannot be inferred from those; ask about
 * hideUi and the experience instead.
 *
 * Set E2E_EXPECT_UI=0 when the stack is running with ISAAC_SIM_UI=0 / --no-ui.
 */
const expectUi = (process.env.E2E_EXPECT_UI ?? '1') !== '0';

test.describe(`streaming mode (expecting ${expectUi ? 'full interface' : 'viewport only'})`, () => {
  test.beforeAll(async () => {
    await waitForPort(
      SIM_HOST,
      SCRIPTING_PORT,
      Number(process.env.E2E_SIM_BOOT_TIMEOUT_MS ?? 10 * 60 * 1000),
      `Isaac Sim remote scripting ${SIM_HOST}:${SCRIPTING_PORT}`,
    );
  });

  test('the interface is loaded and shown, or is not, as configured', async () => {
    const reply = await sendCode(`
import carb
import omni.kit.app

settings = carb.settings.get_settings()
manager = omni.kit.app.get_app().get_extension_manager()
# hideUi is what actually decides whether the interface is drawn into the
# streamed frame; isaacsim.exp.full says which experience was loaded. Both have
# to line up, which is exactly the pair that went wrong during development:
# loading the full experience while SimulationApp still forced hideUi=1 streamed
# a bare viewport out of a fully loaded editor.
print("HIDE_UI:", bool(settings.get("/app/window/hideUi")))
print("FULL_EXPERIENCE:", manager.is_extension_enabled("isaacsim.exp.full"))
`);

    const hideUi = /HIDE_UI:\s*(True|False)/.exec(reply);
    const fullExp = /FULL_EXPERIENCE:\s*(True|False)/.exec(reply);
    expect(hideUi, `no hideUi reading in reply: ${reply}`).not.toBeNull();
    expect(fullExp, `no experience reading in reply: ${reply}`).not.toBeNull();

    if (expectUi) {
      expect(hideUi![1], 'the interface is loaded but hidden — hide_ui was not overridden').toBe(
        'False',
      );
      expect(fullExp![1], 'the full editor experience was not loaded').toBe('True');
    } else {
      expect(hideUi![1], 'the interface is being drawn despite --no-ui').toBe('True');
      expect(fullExp![1], 'the full editor experience loaded despite --no-ui').toBe('False');
    }
  });
});
