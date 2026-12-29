// Magpie host entry. Import is deliberately side-effect free.
import { fileURLToPath } from "node:url";
import path from "node:path";
import { startService, defaultInstallRoot, validateProfile, validateAccelerator } from "./service/server.mjs";

const PLUGIN_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_PORT = 39471;
let starting = null;

function normalizePort(value) {
  const n = value == null || value === "" ? DEFAULT_PORT : Number(value);
  return Number.isInteger(n) && n > 0 && n < 65536 ? n : DEFAULT_PORT;
}

export default {
  id: "magpie-privacy-ensemble",
  server: async (_input, options = {}) => {
    if (!starting) {
      starting = startService({
        port: normalizePort(options.port),
        profile: validateProfile(options.profile),
        accelerator: validateAccelerator(options.accelerator),
        installRoot: defaultInstallRoot(),
        pluginDir: PLUGIN_DIR
      }).catch((error) => {
        starting = null;
        throw error;
      });
    }
    await starting;
    return {};
  }
};
