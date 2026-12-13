"use strict";
// Isolated helper output only. The ordinary build/updater folder is ineligible.
// A new controller, config or SDK output requires new reviewed pins.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");

const binary = "ChiefTransferController.exe";
const controller = "e680bd28af85989368f59ff2e15866e7acccbc7df22188118abea2623233bd7b";
const companion = "051099983b896673909e01a1f631b6652abb88da95c9f06f3efef4be033091fa";
const folder = path.resolve(__dirname, "../updater-helper/bin/Transfer/reviewed");
function check(ok) {
  if (!ok) throw new Error("Unexpected paired controller inputs.");
}

function input(name, digest) {
  const file = path.join(folder, name);
  const stat = fs.lstatSync(file);
  check(stat.isFile() && !stat.isSymbolicLink() && stat.nlink === 1 &&
    stat.size > 0 && stat.size <= 1024 * 1024 && fs.realpathSync.native(file) === file);
  const bytes = fs.readFileSync(file);
  check(createHash("sha256").update(bytes).digest("hex") === digest);
  return file;
}

exports.inspect = function inspect() {
  check(fs.realpathSync.native(folder) === folder);
  const names = fs.readdirSync(folder);
  check(names.length === 2 && names.includes(binary) && names.includes(binary + ".config"));
  input(binary + ".config", companion);
  return Object.freeze({ path: input(binary, controller) });
};
