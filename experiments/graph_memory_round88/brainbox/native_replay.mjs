/** Run the upstream evaluator with unchanged options and export an opaque P2 audit. */
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync, writeFileSync} from "node:fs";
import {resolve, join} from "node:path";
import {pathToFileURL} from "node:url";
import {gunzipSync, gzipSync} from "node:zlib";

const [runtimeDir, outputDir] = process.argv.slice(2).map(p=>resolve(p));
const get = p=>JSON.parse(readFileSync(join(runtimeDir,p),"utf8"));
const nativeImport = p=>import(pathToFileURL(join(runtimeDir,p)).href);
const {parseOpenHands} = await nativeImport("src/eval/trajectory.js");
const {replay} = await nativeImport("src/eval/replay.js");
const {openDb} = await nativeImport("src/db.js");
const sql = openDb(":memory:");
const sqlite = sql.prepare("select sqlite_version() as v").get().v;
sql.close();
const selection = get("roster.json");
const source = get("paper/evidence.json");
const published = source.runs.swe;
const trajectories = [];
const tasks = [];
const auditIndex = new Map();
// Node bindings to SQLite, production engine and scorer see only parsed data.
// No shell, patch application, agent tools, or source-code checkout of these tasks.
const ordinalMap = (mapping,key)=>{
  if (!mapping.has(key)) mapping.set(key,mapping.size);
  return mapping.get(key);
};
const maps = new Map();
for (const item of selection.selected) {
  const blob = gunzipSync(readFileSync(join(runtimeDir,`private-${item.offset}.json.gz`)));
  const row = JSON.parse(blob);
  assert.equal(row.repo,item.repo);
  assert.equal(row.instance_id,item.instance);
  const t = parseOpenHands(row);
  trajectories.push(t);
  const repoMaps = maps.get(t.repo) || {file:new Map(),tool:new Map()};
  maps.set(t.repo,repoMaps);
  const events=[];
  for (const e of t.events) {
    if (e.kind==="tool") events.push([e.ts_index,"tool",ordinalMap(repoMaps.tool,e.tool)]);
    if ((e.kind==="read" || e.kind==="edit") && e.path)
      events.push([e.ts_index,e.kind,ordinalMap(repoMaps.file,e.path)]);
  }
  const task = {repo:t.repo,instance:item.instance,offset:item.offset,id:t.id,order:t.created_order,
    resolved:Number(t.outcome.resolved),parsedSha256:createHash("sha256").update(JSON.stringify([t.id,t.repo,t.events,t.task_text,t.edited_files])).digest("hex"),
    eventCount:t.events.length,events,probes:[]};
  tasks.push(task);
  auditIndex.set(t.id,task);
}
let current;
const options = {...published.options, onProbeResult({label,trajectoryId,gold,rankings}) {
  if (label!=="p2") return;
  const task=auditIndex.get(trajectoryId);
  assert.equal(current.trajectoryId,trajectoryId);
  const file=maps.get(task.repo).file;
  assert.equal(file.get(gold[0]),current.gold);
  assert.equal(gold.length,1);
  current.rankings=Object.fromEntries(Object.entries(rankings).map(([k,paths])=>[k,paths.map(p=>file.get(p))]));
}};
const start=performance.now();
const summary=await replay(trajectories,options,({trajectory,eventIndex,candidateUniverse,probe})=>{
  if (probe!=="p2") return;
  const t=auditIndex.get(trajectory.id);
  const e=trajectory.events[eventIndex];
  const file=maps.get(t.repo).file;
  current={trajectoryId:t.id,index:eventIndex,gold:file.get(e.path),size:candidateUniverse.size,eligible:candidateUniverse.has(e.path)};
  t.probes.push(current);
});
const wallSeconds=(performance.now()-start)/1000;
const fixture={schema:1,sourceRevision:"2585acb73ad2140dc4f57e5a726b45675f508015",selection, tasks};
writeFileSync(join(outputDir,"p2_audit.json.gz"),gzipSync(JSON.stringify(fixture),{level:9}));
const native={versions:{node:process.version,platform:process.platform,arch:process.arch,sqlite,icu:process.versions.icu},wallSeconds,
  publishedSha256:published.sha256,inspectedRevision:source.inspected_source_revision,
  original:{options:published.options,source:published.source,coverage:published.summary.coverage,
   methods:published.summary.methods.filter(m=>m.probe==="p2").map(({method,samples,metrics})=>({method,samples,metrics}))},
  reproduced:{coverage:summary.coverage,methods:summary.methods.filter(m=>m.probe==="p2"),comparisons:summary.comparisons.filter(m=>m.probe==="p2")}};
writeFileSync(join(outputDir,"native.json"),JSON.stringify(native,null,2)+"\n");
console.log(JSON.stringify({tasks:tasks.length,wallSeconds,p2:summary.coverage.p2,methods:native.reproduced.methods.map(m=>[m.method,m.metrics.mrr])}));
