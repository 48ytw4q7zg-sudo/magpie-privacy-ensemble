import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

const pkg = JSON.parse(fs.readFileSync(new URL("../package.json", import.meta.url), "utf8"));

test("Magpie manifest exposes a hosted setup page and a privacy-model launcher", () => {
  assert.equal(pkg.main, "./index.mjs");
  assert.equal(pkg.magpie.page.file, "page/index.html");
  assert.equal(pkg.magpie.page.service.port, pkg.magpie.options.port);
  assert.equal(pkg.magpie.privacyModels.command, "scripts/run.cmd");
  assert.ok(pkg.keywords.includes("magpie-plugin"));
  assert.ok(pkg.keywords.includes("magpie-page"));
  assert.ok(pkg.files.includes("service"));
  assert.ok(pkg.files.includes("page"));
  assert.ok(pkg.files.includes("scripts/setup.ps1"));
});

test("model weights and managed Python runtime are not bundled in the package", () => {
  assert.ok(!pkg.files.includes("models"));
  assert.ok(!pkg.files.includes(".venv"));
  assert.ok(!pkg.files.includes("python"));
});


test("package version follows the project submission-count policy", () => {
  const policy = fs.readFileSync(new URL("../PROJECT_VERSIONING.md", import.meta.url), "utf8");
  const changelog = fs.readFileSync(new URL("../CHANGELOG.md", import.meta.url), "utf8");
  assert.ok(policy.includes(pkg.version));
  const firstVersionEntry = changelog.split(/\r?\n/).find((line) => line.startsWith("## "));
  assert.equal(firstVersionEntry, "## " + pkg.version + " - 2026-12-29");
});

test("the setup page only references packaged assets and does not inject HTML strings", () => {
  const html = fs.readFileSync(new URL("../page/index.html", import.meta.url), "utf8");
  const script = fs.readFileSync(new URL("../page/boot.js", import.meta.url), "utf8");
  assert.doesNotMatch(html, /service-placeholder\\.css/);
  assert.doesNotMatch(script, /\\.innerHTML\\s*=/);
});


test("runtime version fallbacks and user-facing release metadata match package.json", () => {
  const version = pkg.version;
  for (const relative of ["../service/server.mjs", "../service/ui/app.js", "../page/boot.js"]) {
    const source = fs.readFileSync(new URL(relative, import.meta.url), "utf8");
    assert.ok(source.includes('"' + version + '"'), relative + " has a stale version fallback");
  }
  const readme = fs.readFileSync(new URL("../README.md", import.meta.url), "utf8");
  const policy = fs.readFileSync(new URL("../PROJECT_VERSIONING.md", import.meta.url), "utf8");
  assert.ok(readme.includes("`" + version + "`"));
  assert.ok(policy.includes("`" + version + "`"));
});

test("safe profile is accepted by the installer and page registration", () => {
  const setup = fs.readFileSync(new URL("../scripts/setup.ps1", import.meta.url), "utf8");
  const service = fs.readFileSync(new URL("../service/server.mjs", import.meta.url), "utf8");
  const page = fs.readFileSync(new URL("../page/boot.js", import.meta.url), "utf8");
  assert.match(setup, /ValidateSet\("daily", "safe", "balanced", "strict"\)/);
  assert.match(service, /new Set\(\["daily", "safe", "balanced", "strict"\]\)/);
  assert.match(page, /\["daily", "safe", "balanced", "strict"\]/);
});

test("retry does not override the originally selected profile or accelerator", () => {
  const service = fs.readFileSync(new URL("../service/server.mjs", import.meta.url), "utf8");
  const ui = fs.readFileSync(new URL("../service/ui/app.js", import.meta.url), "utf8");
  assert.match(service, /activeState\?\.profile \|\| installOptions\.profile/);
  assert.match(service, /activeState\?\.accelerator \|\| installOptions\.accelerator/);
  assert.doesNotMatch(ui, /profile: "strict"/);
  assert.doesNotMatch(ui, /accelerator: "auto"/);
});

test("PowerShell 5.1 fallback explicitly enables TLS 1.2", () => {
  const setup = fs.readFileSync(new URL("../scripts/setup.ps1", import.meta.url), "utf8");
  assert.match(setup, /SecurityProtocolType\]::Tls12/);
});
