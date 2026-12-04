import { expect, test } from '@playwright/test';
import { SIGNAL_PORT, SIM_HOST, waitForPort } from './wait-for-sim';

/**
 * End-to-end proof that the base container streams to a browser:
 * Chrome loads the frontend, negotiates WebRTC with the headless simulator, and
 * decodes real frames of the rendered viewport.
 */
test.describe('Isaac Sim WebRTC livestream', () => {
  test.beforeAll(async () => {
    // Fail with "the simulator never came up" rather than with a confusing
    // browser-side timeout when compose isn't running or is still loading.
    await waitForPort(
      SIM_HOST,
      SIGNAL_PORT,
      Number(process.env.E2E_SIM_BOOT_TIMEOUT_MS ?? 10 * 60 * 1000),
      `Isaac Sim WebRTC signaling ${SIM_HOST}:${SIGNAL_PORT}`,
    );
  });

  test('Chrome connects and decodes video frames from the simulator', async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    await page.goto('/?autoconnect=1');

    await expect(page.getByTestId('app')).toBeVisible();

    // The library reports `streaming` once the peer connection is up. That is
    // necessary but not sufficient — see the frame assertions below.
    await expect(page.locator('html')).toHaveAttribute('data-stream-state', 'streaming', {
      timeout: 180_000,
    });
    await expect(page.getByTestId('state-badge')).toHaveText('streaming');

    const video = page.getByTestId('remote-video');
    await expect(video).toBeVisible();

    // Frames actually decoded. `videoWidth` stays 0 until the first decoded
    // frame, so this is the assertion that separates a real stream from a
    // healthy-looking connection that never produced a picture.
    await expect
      .poll(
        () => video.evaluate((el: HTMLVideoElement) => el.videoWidth),
        { timeout: 120_000, message: 'no video frame was ever decoded' },
      )
      .toBeGreaterThan(0);

    const dimensions = await video.evaluate((el: HTMLVideoElement) => ({
      width: el.videoWidth,
      height: el.videoHeight,
    }));
    expect(dimensions.height).toBeGreaterThan(0);

    // Playback is advancing, i.e. frames keep arriving rather than one poster
    // frame having landed and the pipe having gone quiet.
    const firstReading = await video.evaluate((el: HTMLVideoElement) => ({
      time: el.currentTime,
      frames: el.getVideoPlaybackQuality?.().totalVideoFrames ?? 0,
    }));
    await page.waitForTimeout(4_000);
    const secondReading = await video.evaluate((el: HTMLVideoElement) => ({
      time: el.currentTime,
      frames: el.getVideoPlaybackQuality?.().totalVideoFrames ?? 0,
    }));

    expect(
      secondReading.time > firstReading.time || secondReading.frames > firstReading.frames,
      `stream stalled: t ${firstReading.time}->${secondReading.time}, ` +
        `frames ${firstReading.frames}->${secondReading.frames}`,
    ).toBe(true);
    expect(secondReading.frames).toBeGreaterThan(0);

    // The picture has content. A blank viewport (a camera aimed at nothing, a
    // stage that never loaded) still decodes perfectly well as a uniform grey
    // rectangle, and every assertion above passes on it.
    const spread = await video.evaluate((el: HTMLVideoElement) => {
      const canvas = document.createElement('canvas');
      canvas.width = Math.min(el.videoWidth, 320);
      canvas.height = Math.min(el.videoHeight, 180);
      const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
      ctx.drawImage(el, 0, 0, canvas.width, canvas.height);
      const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);

      let min = 255;
      let max = 0;
      for (let i = 0; i < data.length; i += 4) {
        const luma = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
        if (luma < min) min = luma;
        if (luma > max) max = luma;
      }
      return { min, max, range: max - min };
    });

    expect(
      spread.range,
      `decoded frame is a flat colour (luma ${spread.min}..${spread.max}); the ` +
        'stream is up but the viewport is blank — check the camera and the scene',
    ).toBeGreaterThan(8);

    await test.info().attach('stream-frame.png', {
      body: await page.screenshot({ fullPage: false }),
      contentType: 'image/png',
    });

    // Attached rather than asserted on. The streaming library logs errors for
    // ordinary events on a healthy connection (ICE candidates that lose the
    // race, for one), so failing the run on console noise would make this test
    // cry wolf. They are here for whoever reads a failure report.
    if (consoleErrors.length > 0) {
      await test.info().attach('console-errors.txt', {
        body: consoleErrors.join('\n'),
        contentType: 'text/plain',
      });
    }
  });
});
