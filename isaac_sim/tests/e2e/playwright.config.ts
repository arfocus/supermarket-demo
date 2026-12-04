import { defineConfig } from '@playwright/test';

/**
 * Real Google Chrome, not Playwright's bundled Chromium.
 *
 * Isaac Sim's livestream negotiates H.264, and the open-source Chromium builds
 * Playwright ships do not carry the proprietary decoder. Against them the
 * signaling handshake completes and the peer connection reaches `connected`,
 * then no frame ever decodes — a failure that looks like a network problem and
 * is not one. `channel: 'chrome'` uses the system Chrome install instead.
 */
export default defineConfig({
  testDir: '.',
  // Isaac Sim's livestream is single-session: a second browser negotiating
  // while the first holds the encoder wedges the stream for both.
  workers: 1,
  fullyParallel: false,
  // A cold simulator compiles RTX shaders before it renders its first frame.
  timeout: Number(process.env.E2E_TEST_TIMEOUT_MS ?? 5 * 60 * 1000),
  expect: { timeout: 30_000 },
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  outputDir: 'test-results',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:5556',
    channel: 'chrome',
    headless: process.env.E2E_HEADED ? false : true,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    launchOptions: {
      args: [
        // The stream's <video> is muted and autoplays; without this Chrome
        // blocks playback and currentTime never advances.
        '--autoplay-policy=no-user-gesture-required',
        // Isaac Sim's signaling is plain HTTP/WS on a LAN address.
        '--allow-running-insecure-content',
        '--disable-web-security',
      ],
    },
  },
});
