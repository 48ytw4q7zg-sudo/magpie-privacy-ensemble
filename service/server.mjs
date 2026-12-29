// Magpie page service and automatic first-run installer.
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import crypto from "node:crypto";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const SERVICE_DIR = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_DIR = path.dirname(SERVICE_DIR);
const UI_DIR = path.join(SERVICE_DIR, "ui");
const TOKEN = crypto.randomBytes(32).toString("hex");
const TOKEN_HEADER = "x-magpie-privacy-setup";
const PROFILES = new Set(["daily", "safe", "balanced", "strict"]);
const ACCELERATORS = new Set(["auto", "cpu", "cuda126"]);
const MAX_BODY = 64 * 1024;
const LOG_LIMIT = 80;

let instance = null;
let child = null;
let activeState = null;
let installOptions = { profile: "strict", accelerator: "auto" };

export function defaultInstallRoot(env = process.env, home = os.homedir()) {
  const base = env.LOCALAPPDATA || path.join(home, "AppData", "Local");
  return path.resolve(base, "Magpie", "PrivacyEnsemble");
}

export function validateProfile(value) {
  const profile = typeof value === "string" ? value.toLowerCase() : "";
  return PROFILES.has(profile) ? profile : "strict";
}

export function validateAccelerator(value) {
  const accelerator = typeof value === "string" ? value.toLowerCase() : "";
  return ACCELERATORS.has(accelerator) ? accelerator : "auto";
}

export function validateReturnTo(value) {
  if (typeof value !== "string" || value.length > 4096) return "";
  try {
    const url = new URL(value);
    if (!["http:", "wails:"].includes(url.protocol)) return "";
    if (url.username || url.password) return "";
    if (!/^\/_magpie\/plugin\/[A-Za-z0-9_-]+\/page\/index\.html$/.test(url.pathname)) return "";
    if (url.protocol === "wails:" && url.hostname !== "localhost") return "";
    if (url.protocol === "http:" && !["wails.localhost", "localhost", "127.0.0.1"].includes(url.hostname)) return "";
    return url.toString();
  } catch {
    return "";
  }
}

export function parseJsonText(text) {
  if (typeof text !== "string") throw new TypeError("JSON input must be text");
  return JSON.parse(text.charCodeAt(0) === 0xFEFF ? text.slice(1) : text);
}

function pushLog(line) {
  if (!activeState) return;
  const safe = String(line || "").replace(/\u0000/g, "").slice(0, 500);
  if (!safe) return;
  const match = safe.match(/^PROGRESS:(\d{1,3}):(.*)$/);
  if (match) {
    activeState.progress = Math.min(100, Math.max(0, Number(match[1])));
    activeState.message = match[2].slice(0, 160);
  } else {
    activeState.logs.push(safe);
    if (activeState.logs.length > LOG_LIMIT) activeState.logs.splice(0, activeState.logs.length - LOG_LIMIT);
  }
}

export function isInstallComplete(installRoot, data) {
  if (!data || typeof data.modelPath !== "string" || !path.isAbsolute(data.modelPath)) return false;
  if (!PROFILES.has(data.profile)) return false;

  const expectedModelPath = path.resolve(installRoot, "models", data.profile);
  if (path.resolve(data.modelPath) !== expectedModelPath) return false;

  const required = [
    path.join(installRoot, "venv", "Scripts", "python.exe"),
    path.join(expectedModelPath, "profile.json"),
    path.join(expectedModelPath, "astrlink", "model_int8.onnx"),
    path.join(expectedModelPath, "astrlink", "model_int8.onnx_data"),
    path.join(expectedModelPath, "astrlink", "tokenizer.json"),
    path.join(expectedModelPath, "gliner2", "config.json"),
    path.join(expectedModelPath, "gliner2", "encoder_config", "config.json"),
    path.join(expectedModelPath, "gliner2", "model.safetensors"),
    path.join(expectedModelPath, "gliner2", "tokenizer.json"),
    path.join(expectedModelPath, "privacy-filter-q8.gguf"),
    path.join(expectedModelPath, "pf-serve", "pf-serve.exe")
  ];
  return required.every((file) => {
    try { return fs.statSync(file).isFile(); } catch { return false; }
  });
}

function readExistingInstall(installRoot) {
  try {
    const data = parseJsonText(fs.readFileSync(path.join(installRoot, "install-result.json"), "utf8"));
    return isInstallComplete(installRoot, data) ? data : null;
  } catch {
    return null;
  }
}

function htmlEscape(value) {
  return String(value || "").replace(/&/g, "&amp;").replace(/"/g, "&quot;")
    .replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function jsonResponse(data, status = 200, corsOrigin = null) {
  const headers = {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff"
  };
  if (corsOrigin) {
    headers["access-control-allow-origin"] = corsOrigin;
    headers["access-control-allow-headers"] = "content-type, accept, " + TOKEN_HEADER;
    headers["access-control-allow-methods"] = "GET, POST, OPTIONS";
    headers["vary"] = "Origin";
  }
  return new Response(JSON.stringify(data), { status, headers });
}

export function originAllowed(request, port) {
  const origin = request.headers.get("origin");
  if (!origin) return true;
  return origin === "http://127.0.0.1:" + port || origin === "http://localhost:" + port;
}

function corsOrigin(request, port) {
  const origin = request.headers.get("origin");
  if (origin === "http://127.0.0.1:" + port || origin === "http://localhost:" + port) return origin;
  return null;
}

function tokenAllowed(request) {
  const got = Buffer.from(String(request.headers.get(TOKEN_HEADER) || ""));
  const want = Buffer.from(TOKEN);
  return got.length === want.length && crypto.timingSafeEqual(got, want);
}

export async function readJson(request) {
  const reader = request.body?.getReader();
  if (!reader) return {};

  const chunks = [];
  let totalBytes = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const chunk = Buffer.from(value);
      totalBytes += chunk.length;
      if (totalBytes > MAX_BODY) {
        await reader.cancel().catch(() => {});
        throw new Error("request body too large");
      }
      chunks.push(chunk);
    }
  } finally {
    try { reader.releaseLock(); } catch {}
  }

  const text = Buffer.concat(chunks, totalBytes).toString("utf8");
  try { return text ? JSON.parse(text) : {}; }
  catch { throw new Error("request body is not valid JSON"); }
}

function responseHeaders(port) {
  const loopback = "http://127.0.0.1:" + port;
  return {
    "cache-control": "no-store",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "content-security-policy": [
      "default-src 'self' " + loopback,
      "script-src 'self' " + loopback,
      "style-src 'self' 'unsafe-inline' " + loopback,
      "img-src 'self' data: " + loopback,
      "connect-src 'self' " + loopback,
      "object-src 'none'",
      "base-uri 'none'",
      "form-action 'none'",
      "frame-ancestors 'none'"
    ].join("; ")
  };
}

function staticResponse(file, contentType, port, returnTo) {
  try {
    let body = fs.readFileSync(file);
    if (contentType.startsWith("text/html")) {
      const injected = '<meta name="setup-token" content="' + TOKEN + '">' +
        '<meta name="setup-return" content="' + htmlEscape(returnTo) + '">';
      body = Buffer.from(body.toString("utf8").replace("</head>", injected + "</head>"), "utf8");
    }
    return new Response(body, {
      status: 200,
      headers: {
        ...responseHeaders(port),
        "content-type": contentType,
        "content-length": String(body.length)
      }
    });
  } catch {
    return new Response("setup UI file is missing", { status: 500 });
  }
}

function safeState() {
  if (!activeState) return { status: "idle", progress: 0, message: "Ready", logs: [] };
  return {
    status: activeState.status,
    profile: activeState.profile,
    accelerator: activeState.accelerator,
    progress: activeState.progress,
    message: activeState.message,
    logs: activeState.logs.slice(-LOG_LIMIT),
    modelPath: activeState.modelPath || "",
    revision: activeState.revision || "",
    error: activeState.error || ""
  };
}

function startInstall({ installRoot, profile, accelerator, returnTo }) {
  if (child) return { ok: false, error: "An installation is already running." };
  if (process.platform !== "win32") {
    return { ok: false, error: "Automatic setup currently supports Windows 10/11 x64. Other platforms are not configured by this build." };
  }

  const script = path.join(PLUGIN_DIR, "scripts", "setup.ps1");
  if (!fs.existsSync(script)) return { ok: false, error: "scripts/setup.ps1 is missing from the installed plugin." };

  activeState = {
    status: "running",
    profile: validateProfile(profile),
    accelerator: validateAccelerator(accelerator),
    progress: 1,
    message: "Preparing the automatic installer",
    logs: [],
    modelPath: "",
    revision: "",
    error: "",
    returnTo
  };

  const args = [
    "-NoLogo", "-NoProfile", "-NonInteractive",
    "-ExecutionPolicy", "Bypass",
    "-File", script,
    "-InstallRoot", installRoot,
    "-Profile", activeState.profile,
    "-Accelerator", activeState.accelerator
  ];

  try {
    child = spawn("powershell.exe", args, {
      cwd: PLUGIN_DIR,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"]
    });
  } catch (error) {
    child = null;
    activeState.status = "error";
    activeState.error = "Could not start PowerShell: " + String(error.message || error);
    return { ok: false, error: activeState.error };
  }

  let stdoutBuffer = "";
  let stderrBuffer = "";
  const consume = (chunk, isError) => {
    let value = (isError ? stderrBuffer : stdoutBuffer) + chunk.toString("utf8");
    if (value.length > 16 * 1024) value = value.slice(-16 * 1024);
    const lines = value.split(/\r?\n/);
    value = lines.pop() || "";
    for (const line of lines) pushLog(line);
    if (isError) stderrBuffer = value;
    else stdoutBuffer = value;
  };

  child.stdout.on("data", (chunk) => consume(chunk, false));
  child.stderr.on("data", (chunk) => consume(chunk, true));
  child.on("error", (error) => {
    pushLog("PowerShell process error: " + String(error.message || error));
    if (activeState) {
      activeState.status = "error";
      activeState.error = "PowerShell could not run the installer.";
    }
    child = null;
  });
  child.on("close", (code) => {
    if (stdoutBuffer) pushLog(stdoutBuffer);
    if (stderrBuffer) pushLog(stderrBuffer);
    child = null;
    if (!activeState) return;
    if (code !== 0) {
      activeState.status = "error";
      activeState.error = "Installer exited with code " + String(code) + ". Completed downloads and caches are retained; press Retry.";
      return;
    }
    try {
      const result = parseJsonText(fs.readFileSync(path.join(installRoot, "install-result.json"), "utf8"));
      if (!isInstallComplete(installRoot, result)) throw new Error("one or more installed files are missing");
      activeState.status = "success";
      activeState.progress = 100;
      activeState.message = "All dependencies and all three model backends are ready.";
      activeState.modelPath = result.modelPath;
      activeState.revision = result.revision || "0.3.10";
      activeState.profile = result.profile || activeState.profile;
      activeState.accelerator = result.accelerator || activeState.accelerator;
      pushLog("PROGRESS:100:Setup complete");
    } catch (error) {
      activeState.status = "error";
      activeState.error = "The installer finished, but its result is invalid: " + String(error.message || error);
    }
  });

  return { ok: true };
}

async function handle(request, port, installRoot) {
  const url = new URL(request.url);
  const host = String(request.headers.get("host") || "").toLowerCase();
  const allowedHosts = new Set([
    "127.0.0.1:" + port,
    "localhost:" + port,
    "[::1]:" + port
  ]);
  if (!allowedHosts.has(host) || !originAllowed(request, port)) return new Response("forbidden", { status: 403 });

  if (url.pathname.startsWith("/api/")) {
    const cors = corsOrigin(request, port);
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "access-control-allow-origin": cors || "null",
          "access-control-allow-headers": "content-type, accept, " + TOKEN_HEADER,
          "access-control-allow-methods": "GET, POST, OPTIONS",
          "access-control-max-age": "600",
          "vary": "Origin"
        }
      });
    }
    if (!tokenAllowed(request)) return jsonResponse({ ok: false, error: "Unauthorized. Reload the setup page." }, 401, cors);
    if (request.method === "GET" && url.pathname === "/api/status") {
      return jsonResponse(safeState(), 200, cors);
    }
    if (request.method === "POST" && url.pathname === "/api/retry") {
      try {
        const body = await readJson(request);
        const returnTo = validateReturnTo(body.returnTo);
        if (!returnTo) return jsonResponse({ ok: false, error: "Return URL is invalid. Reopen the plugin page from Magpie." }, 400, cors);
        if (child) return jsonResponse({ ok: false, error: "An installation is already running." }, 409, cors);
        const started = startInstall({
          installRoot,
          profile: body.profile == null
            ? (activeState?.profile || installOptions.profile)
            : validateProfile(body.profile),
          accelerator: body.accelerator == null
            ? (activeState?.accelerator || installOptions.accelerator)
            : validateAccelerator(body.accelerator),
          returnTo
        });
        return jsonResponse(started, started.ok ? 202 : 400, cors);
      } catch (error) {
        return jsonResponse({ ok: false, error: String(error.message || error) }, 400, cors);
      }
    }
    return jsonResponse({ ok: false, error: "Not found." }, 404, cors);
  }

  if (request.method !== "GET") return new Response("method not allowed", { status: 405 });
  const returnTo = validateReturnTo(url.searchParams.get("returnTo") || "");
  const fileMap = new Map([
    ["/", [path.join(UI_DIR, "index.html"), "text/html; charset=utf-8"]],
    ["/setup", [path.join(UI_DIR, "index.html"), "text/html; charset=utf-8"]],
    ["/app.js", [path.join(UI_DIR, "app.js"), "text/javascript; charset=utf-8"]],
    ["/style.css", [path.join(UI_DIR, "style.css"), "text/css; charset=utf-8"]]
  ]);
  const asset = fileMap.get(url.pathname);
  if (!asset) return new Response("not found", { status: 404 });

  if (!activeState) {
    const previous = readExistingInstall(installRoot);
    if (previous) {
      activeState = {
        status: "ready",
        profile: previous.profile || "strict",
        accelerator: previous.accelerator || "auto",
        progress: 100,
        message: "A complete installation already exists.",
        logs: [],
        modelPath: previous.modelPath,
        revision: previous.revision || "0.3.10",
        error: "",
        returnTo
      };
    } else if (returnTo) {
      startInstall({
        installRoot,
        profile: installOptions.profile,
        accelerator: installOptions.accelerator,
        returnTo
      });
    }
  }
  if (returnTo && activeState) activeState.returnTo = returnTo;
  if (!activeState) activeState = { status: "idle", progress: 0, message: "Open this page from Magpie to begin setup.", logs: [] };

  return staticResponse(asset[0], asset[1], port, returnTo);
}

export async function startService(options = {}) {
  if (instance) return instance.port;
  if (typeof Bun === "undefined" || typeof Bun.serve !== "function") {
    throw new Error("The setup service needs the Bun runtime provided by Magpie.");
  }
  const requested = Number(options.port || 39471);
  const port = Number.isInteger(requested) && requested > 0 && requested < 65536 ? requested : 39471;
  const installRoot = path.resolve(options.installRoot || defaultInstallRoot());
  installOptions = {
    profile: validateProfile(options.profile),
    accelerator: validateAccelerator(options.accelerator)
  };
  fs.mkdirSync(installRoot, { recursive: true });
  instance = Bun.serve({
    hostname: "127.0.0.1",
    port,
    fetch(request) {
      return handle(request, instance.port, installRoot).catch((error) => {
        console.error("[privacy-ensemble] service error:", String(error.message || error));
        return new Response("internal server error", { status: 500 });
      });
    }
  });
  console.log("[privacy-ensemble] local setup service listening on 127.0.0.1:" + instance.port);
  return instance.port;
}
