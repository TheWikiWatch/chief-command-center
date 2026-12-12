'use strict'

// npm-packlist may silently omit files with nested negative extglobs on
// minimatch 11. Stop before writing a package. Normal patterns are unchanged.
module.exports = function ambiguous (pattern) {
  let depth = 0
  let negative = 0
  let inClass = false
  for (let i = 0; i < pattern.length; i++) {
    const c = pattern[i]
    if (c === '\\') {
      i++
      continue
    }
    if (inClass) {
      if (c === ']') inClass = false
      continue
    }
    if (c === '[') {
      inClass = true
    } else if ('!@*?+'.includes(c) && pattern[i + 1] === '(') {
      depth++
      if (c === '!') {
        if (negative) return true
        negative = depth
      }
      i++
    } else if (c === ')' && depth) {
      if (negative === depth) negative = 0
      depth--
    }
  }
  return false
}
