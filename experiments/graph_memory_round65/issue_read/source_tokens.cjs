// Read untrusted source as token data. No repository code is loaded or executed.
const fs = require("node:fs");
const acorn = require("internal/deps/acorn/acorn/dist/acorn");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const results = {};
for (const [id, encoded] of Object.entries(input)) {
  const tokens = [];
  let stopped = false;
  try {
    const source = Buffer.from(encoded, "base64").toString("utf8");
    const parser = acorn.tokenizer(source, { ecmaVersion: "latest", sourceType: "module", allowHashBang: true });
    for (const token of parser) tokens.push(token);
  } catch {
    // A 4096-byte prefix can end inside a string, comment or regexp.
    stopped = true;
  }
  const specs = [];
  for (let i=0; i<tokens.length; i++) {
    const word = tokens[i].value;
    if (!["name","import","export"].includes(tokens[i].type.label)) continue;
    if (!["import","require","from"].includes(word)) continue;
    if (i && tokens[i-1].type.label===".") continue;
    let j=i+1;
    if (tokens[j]?.type.label==="(" && word!=="from") {
      j++;
      if (tokens[j+1]?.type.label!==")") continue;
    } else if (word==="from") {
      let associated=false;
      for (let k=i-1;k>=0 && tokens[k].type.label!==";";k--) {
        if (["import","export"].includes(tokens[k].type.label)) { associated=true; break; }
      }
      if (!associated) continue;
    } else if (word!=="import") continue;
    if (tokens[j]?.type.label==="string" && /^\.\.?\//.test(tokens[j].value)) specs.push(tokens[j].value);
  }
  results[id] = { specs, stopped };
}
process.stdout.write(JSON.stringify({version: acorn.version, results}));
