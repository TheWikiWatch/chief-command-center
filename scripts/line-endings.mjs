// A release carries the repository's bytes: a checkout that converts line endings (core.autocrlf, the default of
// Git for Windows) turns the LF files into CRLF, so the package no longer matches what is committed and every pin
// measured from the repository differs (0.1.57 was built that way). This reads `git ls-files --eol` and names the
// files whose working copy has other line endings than the index.

/** Paths whose working-tree line endings differ from the committed ones (binary files, and files whose eol
 * .gitattributes sets, skipped). */
export function convertedFiles(eolListing) {
  const converted = [];
  for (const line of eolListing.split(/\r?\n/)) {
    const tab = line.indexOf("\t");
    if (tab < 0) continue;
    const [index, work, ...attr] = line.slice(0, tab).trim().split(/\s+/);
    // An explicit eol attribute (.gitattributes: *.cmd text eol=crlf) converts on purpose.
    if (attr.some((a) => a.includes("eol="))) continue;
    const known = (v) => v === "lf" || v === "crlf";
    const i = index?.replace(/^i\//, "");
    const w = work?.replace(/^w\//, "");
    if (known(i) && known(w) && i !== w) converted.push(line.slice(tab + 1));
  }
  return converted;
}

/** One line for the release plan, or a refusal: "" when the checkout has the committed bytes. */
export function lineEndingProblem(eolListing) {
  const files = convertedFiles(eolListing);
  if (!files.length) return "";
  return (
    `This checkout converts line endings (${files.length} files differ from what's committed, e.g. ${files[0]}). ` +
    "Release from a checkout with the committed bytes: git config core.autocrlf false, then git rm -r -q --cached . && git reset -q --hard."
  );
}
