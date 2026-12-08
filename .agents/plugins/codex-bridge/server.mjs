import { spawn } from "node:child_process";
import path from "node:path";
import readline from "node:readline";

const WORKSPACE_ROOT = path.resolve("E:\\MCP");
const SERVER_INFO = { name: "codex-bridge", version: "1.0.0" };
const DEFAULT_PROTOCOL_VERSION = "2024-11-05";

const TOOLS = [
  {
    name: "codex",
    description:
      "Start a new Codex session via `codex exec --json`. Working directory is restricted to E:\\MCP. Returns the threadId and Codex's response.",
    inputSchema: {
      type: "object",
      properties: {
        prompt: {
          type: "string",
          description: "Task instructions for Codex.",
        },
        cwd: {
          type: "string",
          description:
            "Working directory inside E:\\MCP (defaults to E:\\MCP).",
        },
        sandbox: {
          type: "string",
          enum: ["read-only", "workspace-write"],
          description: "Codex sandbox mode (defaults to workspace-write).",
        },
        model: {
          type: "string",
          description: "Optional model override passed via -m.",
        },
        profile: {
          type: "string",
          description: "Optional Codex config profile passed via -p.",
        },
        config: {
          type: "object",
          description:
            "Optional key-value overrides passed via -c key=value.",
          additionalProperties: true,
        },
      },
      required: ["prompt"],
    },
  },
  {
    name: "codex-reply",
    description:
      "Continue an existing Codex session via `codex exec resume <threadId> --json`.",
    inputSchema: {
      type: "object",
      properties: {
        threadId: {
          type: "string",
          description: "The threadId returned by a previous `codex` call.",
        },
        conversationId: {
          type: "string",
          description: "Alias for threadId.",
        },
        prompt: {
          type: "string",
          description: "Follow-up instructions for Codex.",
        },
        model: {
          type: "string",
          description: "Optional model override passed via -m.",
        },
      },
      required: ["prompt"],
    },
  },
];

function sendMessage(msg) {
  process.stdout.write(`${JSON.stringify(msg)}\n`);
}

function sendResult(id, result) {
  sendMessage({ jsonrpc: "2.0", id, result });
}

function sendError(id, code, message, data) {
  const err = { code, message };
  if (data !== undefined) err.data = data;
  sendMessage({ jsonrpc: "2.0", id, error: err });
}

function resolveWorkspaceCwd(requestedCwd) {
  const target = requestedCwd ? path.resolve(requestedCwd) : WORKSPACE_ROOT;
  const rel = path.relative(WORKSPACE_ROOT, target);
  if (rel.startsWith("..") || path.isAbsolute(rel)) {
    throw new Error(
      `Boundary violation: cwd "${target}" is outside ${WORKSPACE_ROOT}`
    );
  }
  return target;
}

function formatTomlValue(value) {
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return JSON.stringify(value);
}

function extractAgentText(item) {
  if (!item || typeof item !== "object") return null;
  if (typeof item.text === "string" && item.text.length > 0) return item.text;
  if (Array.isArray(item.content)) {
    const parts = item.content
      .map((c) => {
        if (typeof c === "string") return c;
        if (c && typeof c.text === "string") return c.text;
        return "";
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join("\n");
  }
  return null;
}

function runCodex(cliArgs, prompt, cwd) {
  return new Promise((resolve) => {
    const child = spawn("cmd.exe", ["/d", "/c", "codex", ...cliArgs], {
      cwd,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdoutBuf = "";
    let stderrBuf = "";
    let threadId = null;
    const messages = [];
    const errors = [];

    const handleLine = (line) => {
      const trimmed = line.trim();
      if (!trimmed) return;
      try {
        const evt = JSON.parse(trimmed);
        if (evt.thread_id && !threadId) {
          threadId = evt.thread_id;
        }
        if (evt.type === "item.completed" && evt.item) {
          if (
            evt.item.type === "agent_message" ||
            evt.item.type === "message"
          ) {
            const text = extractAgentText(evt.item);
            if (text) messages.push(text);
          }
        } else if (evt.type === "error" || evt.type === "turn.failed") {
          const errMsg =
            evt.message || evt.error?.message || JSON.stringify(evt);
          errors.push(errMsg);
        }
      } catch {
        // Non-JSON line on stdout; ignore or keep as fallback
      }
    };

    child.stdout.on("data", (chunk) => {
      stdoutBuf += chunk.toString("utf8");
      let idx;
      while ((idx = stdoutBuf.indexOf("\n")) !== -1) {
        const line = stdoutBuf.slice(0, idx);
        stdoutBuf = stdoutBuf.slice(idx + 1);
        handleLine(line);
      }
    });

    child.stderr.on("data", (chunk) => {
      stderrBuf += chunk.toString("utf8");
    });

    child.on("error", (err) => {
      resolve({
        ok: false,
        threadId,
        text: `Failed to spawn codex: ${err.message}`,
      });
    });

    child.on("close", (code) => {
      if (stdoutBuf.trim()) handleLine(stdoutBuf);

      const finalMsg =
        messages.length > 0 ? messages[messages.length - 1] : "";

      if (code === 0 && finalMsg) {
        const header = threadId ? `[threadId: ${threadId}]\n\n` : "";
        resolve({ ok: true, threadId, text: `${header}${finalMsg}` });
        return;
      }

      const details = [
        finalMsg,
        errors.length > 0 ? `Errors:\n${errors.join("\n")}` : "",
        stderrBuf.trim() ? `Stderr:\n${stderrBuf.trim()}` : "",
      ]
        .filter(Boolean)
        .join("\n\n");

      resolve({
        ok: code === 0,
        threadId,
        text:
          details ||
          `codex exited with code ${code} without producing a response.`,
      });
    });

    child.stdin.write(prompt, "utf8");
    child.stdin.end();
  });
}

async function handleToolCall(name, args = {}) {
  if (name === "codex") {
    if (typeof args.prompt !== "string" || !args.prompt.trim()) {
      return {
        isError: true,
        content: [{ type: "text", text: "Missing required parameter: prompt" }],
      };
    }

    let cwd;
    try {
      cwd = resolveWorkspaceCwd(args.cwd);
    } catch (err) {
      return {
        isError: true,
        content: [{ type: "text", text: err.message }],
      };
    }

    const sandbox =
      args.sandbox === "read-only" ? "read-only" : "workspace-write";
    const cliArgs = ["exec", "--json", "-C", cwd, "-s", sandbox];

    if (typeof args.model === "string" && args.model.trim()) {
      cliArgs.push("-m", args.model.trim());
    }
    if (typeof args.profile === "string" && args.profile.trim()) {
      cliArgs.push("-p", args.profile.trim());
    }
    if (args.config && typeof args.config === "object") {
      for (const [k, v] of Object.entries(args.config)) {
        cliArgs.push("-c", `${k}=${formatTomlValue(v)}`);
      }
    }
    cliArgs.push("-");

    const res = await runCodex(cliArgs, args.prompt, cwd);
    return {
      isError: !res.ok,
      content: [{ type: "text", text: res.text }],
    };
  }

  if (name === "codex-reply") {
    const threadId = args.threadId || args.conversationId;
    if (typeof threadId !== "string" || !threadId.trim()) {
      return {
        isError: true,
        content: [
          { type: "text", text: "Missing required parameter: threadId" },
        ],
      };
    }
    if (typeof args.prompt !== "string" || !args.prompt.trim()) {
      return {
        isError: true,
        content: [{ type: "text", text: "Missing required parameter: prompt" }],
      };
    }

    const cliArgs = ["exec", "resume", "--json"];
    if (typeof args.model === "string" && args.model.trim()) {
      cliArgs.push("-m", args.model.trim());
    }
    cliArgs.push(threadId.trim(), "-");

    const res = await runCodex(cliArgs, args.prompt, WORKSPACE_ROOT);
    return {
      isError: !res.ok,
      content: [{ type: "text", text: res.text }],
    };
  }

  return {
    isError: true,
    content: [{ type: "text", text: `Unknown tool: ${name}` }],
  };
}

const rl = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});

rl.on("line", async (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;

  let req;
  try {
    req = JSON.parse(trimmed);
  } catch (err) {
    sendError(null, -32700, "Parse error", err.message);
    return;
  }

  const { id, method, params } = req;

  // Notifications have no id and expect no response
  if (id === undefined || id === null) {
    return;
  }

  try {
    if (method === "initialize") {
      sendResult(id, {
        protocolVersion: params?.protocolVersion || DEFAULT_PROTOCOL_VERSION,
        capabilities: { tools: {} },
        serverInfo: SERVER_INFO,
      });
    } else if (method === "ping") {
      sendResult(id, {});
    } else if (method === "tools/list") {
      sendResult(id, { tools: TOOLS });
    } else if (method === "tools/call") {
      const result = await handleToolCall(params?.name, params?.arguments);
      sendResult(id, result);
    } else {
      sendError(id, -32601, `Method not found: ${method}`);
    }
  } catch (err) {
    sendError(id, -32603, "Internal error", err.message);
  }
});
