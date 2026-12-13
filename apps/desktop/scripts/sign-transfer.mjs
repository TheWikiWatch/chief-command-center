// Only the release operator stages a protected, independently rebuilt pair.
// This tool never selects an input from options or the ordinary updater.
import sign from "../build/sign.cjs";
import { inspect } from "../build/transfer-input.cjs";

try {
  if (process.argv.length !== 3 || !["check", "sign"].includes(process.argv[2])) throw Error();
  inspect();
  if (process.argv[2] === "sign") {
    await sign.signTransfer();
    console.log("Timestamped controller verified. Compare signer and payload to the retained pair before use.");
  } else {
    console.log("Unsigned controller and companion matched the reviewed inputs.");
  }
} catch {
  console.error("Transfer controller held. Verify isolated output, policy and signing prerequisites.");
  process.exitCode = 1;
}
