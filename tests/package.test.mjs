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
