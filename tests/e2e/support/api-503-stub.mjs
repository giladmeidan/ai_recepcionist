// A stand-in for the API that is "up but failing": every /v1 call answers 503 with the contract's
// ErrorEnvelope, anything else answers 200 (so Playwright's readiness check passes). The create
// call is a server action, so the browser never sees it and `page.route()` cannot fake it; a web
// server started with API_BASE_URL pointing here gets a real HTTP 503 instead.
// Usage: node api-503-stub.mjs <port>
import http from "node:http";
import console from "node:console";
import process from "node:process";

const port = Number(process.argv[2]);
if (!Number.isInteger(port) || port <= 0) {
  console.error("usage: node api-503-stub.mjs <port>");
  process.exit(2);
}

const server = http.createServer((request, response) => {
  if (request.url?.startsWith("/v1/")) {
    response.writeHead(503, { "content-type": "application/json" });
    response.end(
      JSON.stringify({
        error: { code: "database_unavailable", message: "stub", request_id: "stub" },
      }),
    );
    return;
  }
  response.writeHead(200, { "content-type": "text/plain" });
  response.end("ok");
});
server.listen(port, "127.0.0.1");
process.on("SIGTERM", () => server.close(() => process.exit(0)));
