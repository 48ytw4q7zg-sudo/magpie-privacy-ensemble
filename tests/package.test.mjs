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
