// A stand-in for the API that is "up but failing to write": every /v1 call that is not a GET answers 503
// with the contract's ErrorEnvelope, a GET goes to the real API (so a page can be read and its form
// filled in), and anything else answers 200 (so Playwright's readiness check passes). A save is a server
// action, so the browser never sees the call and `page.route()` cannot fake it; a web server started with
// API_BASE_URL pointing here gets a real HTTP 503 instead.
// Usage: node api-503-stub.mjs <port> <port of the real API>
import http from "node:http";
import console from "node:console";
import process from "node:process";

const [port, api] = process.argv.slice(2, 4).map(Number);
if (![port, api].every((n) => Number.isInteger(n) && n > 0)) {
  console.error("usage: node api-503-stub.mjs <port> <port of the real API>");
  process.exit(2);
}

const server = http.createServer((request, response) => {
  if (!request.url?.startsWith("/v1/")) {
    response.writeHead(200, { "content-type": "text/plain" });
    response.end("ok");
    return;
  }
  if (request.method === "GET") {
    const { url: path, headers } = request;
    http
      .get({ host: "127.0.0.1", port: api, path, headers }, (answer) => {
        response.writeHead(answer.statusCode ?? 502, answer.headers);
        answer.pipe(response);
      })
      .on("error", () => response.writeHead(502).end());
    return;
  }
  response.writeHead(503, { "content-type": "application/json" });
  response.end(
    JSON.stringify({
      error: { code: "database_unavailable", message: "stub", request_id: "stub" },
    }),
  );
});
server.listen(port, "127.0.0.1");
process.on("SIGTERM", () => server.close(() => process.exit(0)));
