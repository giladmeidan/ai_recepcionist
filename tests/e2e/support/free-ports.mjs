// Prints `export` lines for the six loopback ports `make e2e` hands to Playwright. A variable that
// is already set wins, so `E2E_WEB_PORT=3199 make e2e` still means port 3199. Used as
// `eval "$(node tests/e2e/support/free-ports.mjs)"`.
import net from "node:net";
import console from "node:console";
import process from "node:process";

const NAMES = [
  "E2E_API_PORT",
  "E2E_WEB_PORT",
  "E2E_STUB_PORT",
  "E2E_WEB_DOWN_PORT",
  "E2E_API_V2_PORT",
  "E2E_WEB_V2_PORT",
];

// Bind every wanted port at once (port 0 = the OS picks), read them, then release them.
const wanted = NAMES.filter((name) => !process.env[name]);
const servers = await Promise.all(
  wanted.map(
    (name) =>
      new Promise((resolve, reject) => {
        const server = net.createServer();
        server.once("error", reject);
        server.listen(0, "127.0.0.1", () => resolve({ name, server }));
      }),
  ),
);
for (const { name, server } of servers) {
  console.log(`export ${name}=${server.address().port}`);
  server.close();
}
