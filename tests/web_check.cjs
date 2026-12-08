// Runs the web page's checker (docs/check.js) under Node, for tests/test_web.py.
// usage: node tests/web_check.cjs replay.rep [...]  ->  JSON list of {dict, text} or {error}
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const source = path.join(__dirname, "..", "docs", "check.js");
vm.runInThisContext(fs.readFileSync(source, "utf8"), { filename: source });
const check = globalThis.SCReplayCheck;

(async () => {
  const out = [];
  for (const file of process.argv.slice(2)) {
    try {
      const result = check.analyze(await check.readReplay(fs.readFileSync(file), path.basename(file)));
      out.push({ dict: check.toDict(result), text: check.toText(result) });
    } catch (e) {
      out.push({ error: e.message, kind: e.name });
    }
  }
  process.stdout.write(JSON.stringify(out));
})();
