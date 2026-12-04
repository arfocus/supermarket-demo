import net from 'node:net';

// 127.0.0.1, not 'localhost'. The scripting socket binds 127.0.0.1 explicitly,
// and on a host that resolves localhost to ::1 first the connection is refused
// on a simulator that is running perfectly well.
export const SIM_HOST = process.env.E2E_SIM_HOST ?? '127.0.0.1';
export const SIGNAL_PORT = Number(process.env.E2E_SIGNAL_PORT ?? 49100);
export const SCRIPTING_PORT = Number(process.env.E2E_SCRIPTING_PORT ?? 8226);

/** Resolves once `host:port` accepts a TCP connection, or rejects on timeout. */
export async function waitForPort(
  host: string,
  port: number,
  timeoutMs: number,
  label = `${host}:${port}`,
): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastError = 'never attempted';

  while (Date.now() < deadline) {
    const ok = await new Promise<boolean>((resolve) => {
      const socket = net.connect({ host, port });
      const done = (result: boolean, err?: Error) => {
        if (err) lastError = err.message;
        socket.destroy();
        resolve(result);
      };
      socket.setTimeout(2_000);
      socket.once('connect', () => done(true));
      socket.once('timeout', () => done(false, new Error('connect timed out')));
      socket.once('error', (err) => done(false, err));
    });
    if (ok) return;
    await new Promise((r) => setTimeout(r, 1_000));
  }

  throw new Error(
    `Timed out after ${timeoutMs}ms waiting for ${label} (last error: ${lastError}). ` +
      'Is `docker compose up` running, and has the simulator finished loading?',
  );
}

/**
 * Send Python to the running simulator's `isaacsim.code_editor.vscode` socket
 * and return the raw reply.
 *
 * Mirrors sim/remote_client.py, including its one subtlety: do NOT half-close
 * the socket after writing. The extension's transport closes on EOF, which
 * races the execution task it just scheduled and truncates the reply. Write,
 * then read until the server closes.
 */
export function sendCode(
  code: string,
  { host = SIM_HOST, port = SCRIPTING_PORT, timeoutMs = 30_000 } = {},
): Promise<string> {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host, port });
    const chunks: Buffer[] = [];
    const timer = setTimeout(() => {
      socket.destroy();
      reject(new Error(`Remote scripting call to ${host}:${port} timed out after ${timeoutMs}ms`));
    }, timeoutMs);

    socket.once('connect', () => socket.write(code, 'utf-8'));
    socket.on('data', (chunk) => chunks.push(chunk));
    socket.once('error', (err) => {
      clearTimeout(timer);
      reject(err);
    });
    socket.once('close', () => {
      clearTimeout(timer);
      resolve(Buffer.concat(chunks).toString('utf-8'));
    });
  });
}
