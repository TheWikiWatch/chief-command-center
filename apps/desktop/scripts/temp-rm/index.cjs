// Only temp@0.9.4 through electron-winstaller uses this API. Keep its callback
// and sync contracts, with no pattern expansion and no recursive deletion
// outside this process's generated Windows-installer scratch directories.
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const root = path.resolve(os.tmpdir());
const resolved = fs.realpathSync(root);
const generated = new RegExp("^si-[0-9]{6,8}-" + process.pid + "-[a-z0-9.]+$");
function checkedOptions(file, options) {
  if (typeof file !== "string" || !path.isAbsolute(file) || file !== path.resolve(file) ||
      path.dirname(file) !== root || !generated.test(path.basename(file)) ||
      fs.realpathSync(root) !== resolved ||
      fs.lstatSync(file, { throwIfNoEntry: false })?.isSymbolicLink()) {
    throw new Error("Unexpected installer temporary directory");
  }
  return { recursive: true, force: true, maxRetries: options.maxBusyTries };
}

function remove(file, options, callback) {
  let safe;
  try {
    safe = checkedOptions(file, options);
  } catch (error) {
    process.nextTick(callback, error);
    return;
  }
  fs.rm(file, safe, callback);
}
remove.sync = (file, options) => fs.rmSync(file, checkedOptions(file, options));
module.exports = remove;
