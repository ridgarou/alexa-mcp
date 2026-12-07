import { createServer as createHttpServer, type IncomingMessage, type ServerResponse } from "node:http";
import { readFileSync, statSync } from "node:fs";
import { createHash, timingSafeEqual } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";

// The existing tools need no protocol session state. Each HTTP POST owns
// its SDK server/transport; the process owns one lazy Alexa connection.
const MAX_BODY = 64 * 1024;
const MAX_ACTIVE = 4;
const hash = (value: string) => createHash("sha256").update(value).digest();

function fail(res: ServerResponse, status: number, message: string): void {
  if (res.destroyed || res.writableEnded) return;
  if (res.headersSent) { res.destroy(); return; }
  res.writeHead(status, { "Content-Type": "application/json", "Connection": "close" });
  res.end(JSON.stringify({ jsonrpc: "2.0", error: { code: -32000, message }, id: null }));
}

async function body(req: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const data = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    size += data.length;
    if (size > MAX_BODY) throw new Error("size");
    chunks.push(data);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

export async function startHttp(factory: () => McpServer): Promise<{ close(): Promise<void> }> {
  const host = process.env.ALEXA_MCP_HTTP_HOST ?? "127.0.0.1";
  const port = Number(process.env.ALEXA_MCP_HTTP_PORT ?? "3001");
  const file = process.env.ALEXA_MCP_HTTP_TOKEN_FILE;
  if (!file || !["127.0.0.1", "0.0.0.0"].includes(host) ||
      !Number.isInteger(port) || port < 1 || port > 65535) throw new Error("HTTP config");
  const stat = statSync(file);
  if (!stat.isFile() || stat.size > 256 || (stat.mode & 0o077) !== 0) throw new Error("HTTP token file");
  const token = readFileSync(file, "utf8").trim();
  if (!/^[a-f0-9]{64}$/.test(token)) throw new Error("HTTP token format");
  const expected = hash("Bearer " + token);
  const allowedHosts = new Set((process.env.ALEXA_MCP_HTTP_ALLOWED_HOSTS ??
    `localhost:${port},127.0.0.1:${port}`).split(",").map(x => x.trim().toLowerCase()).filter(Boolean));
  if (!allowedHosts.size) throw new Error("HTTP hosts");
  let active = 0;
  let closing = false;
  const servers = new Set<McpServer>();
  const http = createHttpServer({ maxHeaderSize: 8192, headersTimeout: 5000,
    requestTimeout: 10000, keepAliveTimeout: 5000 }, (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    void handle(req, res).catch(() => fail(res, 500, "Request failed."));
  });
  http.maxConnections = 32;
  // Bound idle sockets; ongoing upstream calls still follow their own limits.
  http.setTimeout(120000, socket => socket.destroy());

  async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (closing) return fail(res, 503, "Server closing.");
    if (!allowedHosts.has((req.headers.host ?? "").toLowerCase()) ||
        req.headers.origin !== undefined) return fail(res, 403, "Host or origin rejected.");
    if (!timingSafeEqual(hash(req.headers.authorization ?? ""), expected)) {
      res.setHeader("WWW-Authenticate", "Bearer");
      return fail(res, 401, "Authentication required.");
    }
    if (req.url !== "/mcp") return fail(res, 404, "Not found.");
    // Stateless JSON response mode: no unsolicited SSE or DELETE session.
    if (req.method !== "POST") {
      res.setHeader("Allow", "POST");
      return fail(res, 405, "Method not allowed.");
    }
    if (req.headers["mcp-session-id"] !== undefined) return fail(res, 400, "Unexpected session ID.");
    if (req.headers["content-encoding"] !== undefined ||
        !/^application\/json(?:\s*;|$)/i.test(req.headers["content-type"] ?? "")) {
      return fail(res, 415, "JSON required.");
    }
    if (Number(req.headers["content-length"] ?? 0) > MAX_BODY) return fail(res, 413, "Request too large.");
    if (active >= MAX_ACTIVE) return fail(res, 503, "Server busy.");
    active++;
    let server: McpServer | undefined;
    try {
      let parsed: unknown;
      try { parsed = await body(req); }
      catch (err) { return fail(res, err instanceof Error && err.message === "size" ? 413 : 400, "Invalid request body."); }
      // Reject JSON-RPC batches to bound work per request.
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return fail(res, 400, "Single JSON-RPC message required.");
      if (closing || res.destroyed) return fail(res, 503, "Server closing.");
      server = factory();
      servers.add(server);
      const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
      // Keep the transport alive until the response ends, not just until
      // handleRequest dispatches the asynchronous tool handler.
      const done = new Promise<void>(resolve => {
        res.once("finish", resolve);
        res.once("close", resolve);
      });
      await server.connect(transport);
      await transport.handleRequest(req, res, parsed);
      if (!res.writableFinished && !res.destroyed) await done;
    } catch {
      fail(res, 500, "Request failed.");
    } finally {
      if (server) {
        servers.delete(server);
        await server.close().catch(() => {});
      }
      active--;
    }
  }

  await new Promise<void>((resolve, reject) => {
    http.once("error", reject);
    http.listen(port, host, () => { http.removeListener("error", reject); resolve(); });
  });
  return { async close() {
    closing = true;
    const stopped = new Promise<void>((resolve, reject) => http.close(err => err ? reject(err) : resolve()));
    http.closeAllConnections();
    await Promise.all([...servers].map(server => server.close()));
    await stopped;
  } };
}
