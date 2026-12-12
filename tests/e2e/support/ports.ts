// The six loopback ports of the suite. `make e2e` picks free ones and exports them; a run of the
// config on its own falls back to these, away from `make start` (3000, 8010).
function port(name: string, fallback: number): number {
  const value = Number(process.env[name] ?? fallback);
  if (!Number.isInteger(value) || value <= 0 || value > 65535) {
    throw new Error(`${name} must be a port number, got ${process.env[name]}`);
  }
  return value;
}

export const ports = {
  api: port("E2E_API_PORT", 8110),
  web: port("E2E_WEB_PORT", 3100),
  stub: port("E2E_STUB_PORT", 8111),
  webDown: port("E2E_WEB_DOWN_PORT", 3101),
  // T233: the API with `SETUP_AGENT_V2=1` and the web server that talks to it (project `chromium-v2`).
  apiV2: port("E2E_API_V2_PORT", 8112),
  webV2: port("E2E_WEB_V2_PORT", 3102),
};

export const webUrl = `http://127.0.0.1:${ports.web}`;
export const webDownUrl = `http://127.0.0.1:${ports.webDown}`;
export const webV2Url = `http://127.0.0.1:${ports.webV2}`;
