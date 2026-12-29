import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import {
  defaultInstallRoot,
  validateAccelerator,
  validateProfile,
  validateReturnTo
} from "../service/server.mjs";

test("profile and accelerator input are allow-listed", () => {
  assert.equal(validateProfile("balanced"), "balanced");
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
});
