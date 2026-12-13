import { fileURLToPath } from "node:url";
import { checkDesktop } from "./fixtures/managed-start.mjs";

checkDesktop({
  desktop: fileURLToPath(new URL("../../apps/desktop", import.meta.url)),
  readers: fileURLToPath(new URL("../transfer", import.meta.url)),
});
