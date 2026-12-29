import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {
  defaultInstallRoot,
  isInstallComplete,
  parseJsonText,
  originAllowed,
  validateAccelerator,
  validateProfile,
  validateReturnTo,
  readJson
} from "../service/server.mjs";

test("profile and accelerator input are allow-listed", () => {
  assert.equal(validateProfile("balanced"), "balanced");
  assert.equal(validateProfile("safe"), "safe");
  assert.equal(validateProfile("STRICT"), "strict");
  assert.equal(validateProfile("../outside"), "strict");
  assert.equal(validateAccelerator("cuda126"), "cuda126");
  assert.equal(validateAccelerator("powershell"), "auto");
});

test("managed install root stays under local application data", () => {
  const localData = path.resolve("test-local-appdata");
  const expected = path.resolve(localData, "Magpie", "PrivacyEnsemble");
  assert.equal(
    defaultInstallRoot({ LOCALAPPDATA: localData }, process.cwd()),
    expected
  );
});

test("return URLs must point back to a Magpie plugin page", () => {
  const good = "http://127.0.0.1:3417/_magpie/plugin/0123456789abcdef0123456789abcdef/page/index.html";
  assert.equal(validateReturnTo(good), good);
  assert.equal(validateReturnTo("https://example.com/"), "");
  assert.equal(validateReturnTo("file:///C:/secret.txt"), "");
  assert.equal(validateReturnTo("http://127.0.0.1:3417/other"), "");
  assert.equal(validateReturnTo("wails://localhost/_magpie/plugin/0123456789abcdef0123456789abcdef/page/index.html"), "wails://localhost/_magpie/plugin/0123456789abcdef0123456789abcdef/page/index.html");
  assert.equal(validateReturnTo("https://attacker.example/_magpie/plugin/0123456789abcdef0123456789abcdef/page/index.html"), "");
});

test("installer result JSON accepts a UTF-8 BOM from legacy PowerShell 5.1", () => {
  assert.deepEqual(parseJsonText('\uFEFF{"profile":"strict"}'), { profile: "strict" });
  assert.deepEqual(parseJsonText('{"profile":"daily"}'), { profile: "daily" });
  assert.throws(() => parseJsonText("{not-json"), SyntaxError);
});

test("installation is ready only when every required file is under the selected model directory", () => {
  const installRoot = fs.mkdtempSync(path.join(os.tmpdir(), "magpie-privacy-install-"));
  const modelRoot = path.join(installRoot, "models", "strict");
  const requiredFiles = [
    path.join(installRoot, "venv", "Scripts", "python.exe"),
    path.join(modelRoot, "profile.json"),
    path.join(modelRoot, "astrlink", "model_int8.onnx"),
    path.join(modelRoot, "astrlink", "model_int8.onnx_data"),
    path.join(modelRoot, "astrlink", "tokenizer.json"),
    path.join(modelRoot, "gliner2", "config.json"),
    path.join(modelRoot, "gliner2", "encoder_config", "config.json"),
    path.join(modelRoot, "gliner2", "model.safetensors"),
    path.join(modelRoot, "gliner2", "tokenizer.json"),
    path.join(modelRoot, "privacy-filter-q8.gguf"),
    path.join(modelRoot, "pf-serve", "pf-serve.exe")
  ];
  try {
    for (const file of requiredFiles) {
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, "test");
    }
    const result = { profile: "strict", modelPath: modelRoot };
    assert.equal(isInstallComplete(installRoot, result), true);
    fs.rmSync(path.join(modelRoot, "gliner2", "encoder_config", "config.json"));
    assert.equal(isInstallComplete(installRoot, result), false);
    assert.equal(isInstallComplete(installRoot, { ...result, modelPath: installRoot }), false);
    assert.equal(isInstallComplete(installRoot, { ...result, profile: "../outside" }), false);
  } finally {
    fs.rmSync(installRoot, { recursive: true, force: true });
  }
});


test("local API accepts only loopback browser origins and rejects opaque origins", () => {
  const request = (origin) => new Request("http://127.0.0.1:39471/api/status", {
    headers: origin === undefined ? {} : { origin }
  });
  assert.equal(originAllowed(request(undefined), 39471), true);
  assert.equal(originAllowed(request("http://127.0.0.1:39471"), 39471), true);
  assert.equal(originAllowed(request("http://localhost:39471"), 39471), true);
  assert.equal(originAllowed(request("null"), 39471), false);
  assert.equal(originAllowed(request("https://attacker.example"), 39471), false);
});

test("setup service blocks arbitrary framing", () => {
  const source = fs.readFileSync(new URL("../service/server.mjs", import.meta.url), "utf8");
  assert.match(source, /frame-ancestors 'none'/);
  assert.doesNotMatch(source, /frame-ancestors \* wails:/);
});


test("readJson enforces the body byte cap while consuming the request stream", async () => {
  let cancelled = false;
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode("x".repeat(64 * 1024 + 1)));
    },
    cancel() {
      cancelled = true;
    }
  });
  const request = new Request("http://127.0.0.1/api/setup", {
    method: "POST",
    body: stream,
    duplex: "half"
  });
  await assert.rejects(() => readJson(request), /request body too large/);
  assert.equal(cancelled, true);
});

test("readJson parses valid streamed UTF-8 JSON and rejects malformed JSON", async () => {
  const valid = new Request("http://127.0.0.1/api/setup", {
    method: "POST",
    body: JSON.stringify({ label: "中文", enabled: true })
  });
  assert.deepEqual(await readJson(valid), { label: "中文", enabled: true });

  const invalid = new Request("http://127.0.0.1/api/setup", {
    method: "POST",
    body: "{not-json"
  });
  await assert.rejects(() => readJson(invalid), /not valid JSON/);
});
