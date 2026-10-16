"use strict";

// native/native-bridge.ts
var import_node_child_process = require("node:child_process");
var import_node_net = require("node:net");
var import_node_readline = require("node:readline");
var import_node_path = require("node:path");
var root = (0, import_node_path.dirname)(process.argv[1]);
var child = (0, import_node_child_process.spawn)(process.argv[2], ["-B", (0, import_node_path.join)(root, "server.py")], {
  env: { ...process.env, WEBKANBAN_NATIVE_BRIDGE: "1" },
  stdio: ["pipe", "pipe", "inherit", "pipe", "pipe"]
});
process.stdin.pipe(child.stdin);
child.stdout.pipe(process.stdout);
var maximum = 8 * 1024 * 1024;
var nextId = 0;
async function nativeRequest(method, params) {
  const path = process.env.CODEX_APP_TOOLS_PIPE_PATH;
  if (!path) throw Error("Codex did not supply its native command connection.");
  const id = ++nextId;
  return new Promise((resolve, reject) => {
    const socket = (0, import_node_net.createConnection)(path);
    let buffer = Buffer.alloc(0);
    let settled = false;
    const timer = setTimeout(() => finish(Error("The native command response timed out.")), 25e3);
    function finish(error, result) {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      socket.destroy();
      if (error) reject(error);
      else resolve(result);
    }
    socket.on("connect", () => {
      const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
      const header = Buffer.alloc(4);
      header.writeUInt32LE(body.length);
      socket.write(Buffer.concat([header, body]));
    });
    socket.on("data", (data) => {
      buffer = Buffer.concat([buffer, data]);
      if (buffer.length < 4) return;
      const size = buffer.readUInt32LE();
      if (size > maximum || buffer.length > maximum + 4) {
        finish(Error("The native response is too large."));
        return;
      }
      if (buffer.length < size + 4) return;
      try {
        const response = JSON.parse(buffer.subarray(4, size + 4).toString());
        if (response.id !== id) throw Error("The native response has another request ID.");
        if (response.error) throw Error(response.error.message || "The native command failed.");
        finish(void 0, response.result);
      } catch (error) {
        finish(error instanceof Error ? error : Error(String(error)));
      }
    });
    socket.on("error", (error) => finish(error));
    socket.on("close", () => finish(Error("The native command connection closed.")));
  });
}
async function control(request) {
  if (request.method === "check") {
    const catalog = await nativeRequest("tools/list", { threadStartKind: "all" });
    return { available: catalog.tools?.some((tool) => tool.namespace === "codex_app" && tool.name === "send_message_to_thread") === true };
  }
  if (!["send", "state"].includes(request.method)) throw Error("Unknown native command.");
  const p = request.params;
  const reading = request.method === "state";
  const messageId = p.messageId || request.id;
  const result = await nativeRequest("tools/call", {
    callerSource: "codex",
    hostId: process.env.CODEX_APP_TOOLS_CALLER_HOST_ID || "local",
    namespace: "codex_app",
    tool: reading ? "read_thread" : "send_message_to_thread",
    threadId: p.source.threadId,
    turnId: p.source.turnId || `mcp-turn-${messageId}`,
    callId: messageId,
    arguments: reading ? { threadId: p.threadId, hostId: "local", turnLimit: 1, includeOutputs: false, maxOutputCharsPerItem: 0 } : {
      threadId: p.threadId,
      hostId: "local",
      prompt: p.text,
      ...p.model ? { model: p.model } : {},
      ...p.effort ? { thinking: p.effort } : {}
    }
  });
  if (result.success !== true) throw Error("The native send is unconfirmed. Check Start before sending again.");
  const text = result.contentItems?.find((item) => item.type === "inputText")?.text;
  const receipt = JSON.parse(text || "{}");
  if (reading) {
    if (receipt.thread?.id !== p.threadId || receipt.thread?.hostId !== "local") throw Error("Cannot read the native chat state.");
    return { threadId: p.threadId, status: receipt.thread.status?.type };
  }
  if (receipt.threadId !== p.threadId) throw Error("The native send returned another chat.");
  return { threadId: p.threadId };
}
var lines = (0, import_node_readline.createInterface)({ input: child.stdio[3] });
void control({ method: "check" }).then(
  (result) => console.error(`Tidlane native commands: ${result.available ? "ready" : "unavailable"}.`),
  (error) => console.error(`Tidlane native commands unavailable: ${error.message}`)
);
var work = Promise.resolve();
lines.on("line", (line) => {
  work = work.then(async () => {
    let request;
    try {
      request = JSON.parse(line);
      const result = await control(request);
      child.stdio[4].write(JSON.stringify({ id: request.id, result }) + "\n");
    } catch (error) {
      child.stdio[4].write(JSON.stringify({ id: request?.id, error: error instanceof Error ? error.message : String(error) }) + "\n");
    }
  });
});
child.on("error", (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
child.on("exit", (code) => {
  lines.close();
  process.exit(code ?? 1);
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
process.stdin.on("end", () => child.stdin.end());
