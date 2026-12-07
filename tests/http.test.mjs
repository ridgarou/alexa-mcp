import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:net";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

test("native HTTP: private auth, read-only tools, parallel clients and shutdown", { timeout: 30000 }, async () => {
  const dir = await mkdtemp(join(tmpdir(), "alexa-http-test-"));
  const file = join(dir, "token");
  const token = "a".repeat(64);
  await writeFile(file, token, { mode: 0o600 });
  const listener = createServer();
  listener.listen(0, "127.0.0.1");
  await once(listener, "listening");
  const port = listener.address().port;
  await new Promise(resolve => listener.close(resolve));
  const env = { ...process.env, ALEXA_MCP_TRANSPORT: "streamable-http",
    ALEXA_MCP_ALLOW_WRITE: "0", ALEXA_MCP_HTTP_HOST: "127.0.0.1",
    ALEXA_MCP_HTTP_PORT: String(port), ALEXA_MCP_HTTP_ALLOWED_HOSTS: "127.0.0.1:" + port,
    ALEXA_MCP_HTTP_TOKEN_FILE: file, ALEXA_MCP_AUTH_PATH: join(dir, "missing.json") };
  const child = spawn(process.execPath, ["dist/index.js"], { env, stdio: ["ignore", "ignore", "pipe"] });
  const exited = once(child, "exit");
  const url = new URL("http://127.0.0.1:" + port + "/mcp");
  const headers = { Authorization: "Bearer " + token };
  const clients = [];
  try {
    await new Promise((resolve, reject) => {
      let log = "";
      const timer = setTimeout(() => reject(new Error("HTTP startup timeout")), 8000);
      child.stderr.on("data", chunk => {
        log += chunk.toString();
        if (log.includes("ready (transport=streamable-http")) { clearTimeout(timer); resolve(); }
      });
      child.once("exit", () => { clearTimeout(timer); reject(new Error("HTTP process exited before ready")); });
    });
    assert.equal((await fetch(url)).status, 401);
    assert.equal((await fetch(url, { headers: { ...headers, Origin: "https://invalid.example" } })).status, 403);
    assert.equal((await fetch(url, { headers: { Authorization: "Bearer invalid" } })).status, 401);
    assert.equal((await fetch(url, { headers })).status, 405);
    assert.equal((await fetch(url, { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: "x".repeat(65537) })).status, 413);
    for (let i=0; i<2; i++) clients.push(new Client({ name: "offline-test", version: "1.0.0" }));
    await Promise.all(clients.map(client => client.connect(new StreamableHTTPClientTransport(url, { requestInit: { headers } }))));
    const lists = await Promise.all(clients.map(client => client.listTools()));
    for (const list of lists) {
      assert.equal(list.tools.length, 15);
      assert.ok(list.tools.some(t => t.name === "alexa_list_devices"));
      assert.ok(list.tools.some(t => t.name === "alexa_list_routines"));
      assert.ok(!list.tools.some(t => t.name === "alexa_delete_routine"));
    }
    const result = await clients[0].callTool({ name: "alexa_list_devices", arguments: {} });
    assert.equal(result.isError, true);
    assert.match(result.content[0].text, /No Alexa auth found/);
    await clients[0].close();
    assert.equal((await clients[1].listTools()).tools.length, 15);
  } finally {
    await Promise.allSettled(clients.map(c => c.close()));
    child.kill("SIGTERM");
    const [code, signal] = await exited;
    await rm(dir, { recursive: true, force: true });
    assert.equal(signal, null);
    assert.equal(code, 143);
  }
});
