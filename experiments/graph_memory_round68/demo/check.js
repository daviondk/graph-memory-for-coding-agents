/* Run the exact embedded browser ranking code against all original named-path oracles. */
"use strict";
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm"),zlib=require("node:zlib"),crypto=require("node:crypto");
const {strict:assert}=require("node:assert");
const here=__dirname,src=path.join(here,"../event_retraction/claude");
const html=fs.readFileSync(path.join(here,"search-event-memory.html"),"utf8");
const doc=html.match(/<script type="application\/json" id="data">([\s\S]*?)<\/script><script>([\s\S]*?)<\/script>/);
assert(doc);
const bank=JSON.parse(doc[1]),context={};vm.runInNewContext(doc[2],context);
const engine=context.RetractionReplay;
const plain=v=>JSON.parse(JSON.stringify(v));
const old=JSON.parse(zlib.gunzipSync(fs.readFileSync(path.join(src,"oracle.json.gz"))));
const summary={sha256:crypto.createHash("sha256").update(html).digest("hex"),panels:{},original_path_oracle:true};
for(const [w,name] of ["fresh","retained"].entries()){
  const counts={states:0,withdrawal_subsets:0,contract_queries:0,full_matches:0,compact_matches:0,
    low_cost_single_errors:{drop_winners:0,drop_active_only:0,refill_active_only:0,refill_winners:0}};
  for(const [trace,history] of Object.entries(old)){
    for(const entry of history){
      const [step]=entry,c=bank.cases[name][trace+"/"+step],ref=entry[1+w];assert(c);counts.states++;
      for(let m=0;m<ref.length;m++){
        counts.withdrawal_subsets++;
        for(let refill=0;refill<2;refill++){
          counts.contract_queries++;
          const [original,search,combined]=ref[m][refill];
          for(const method of ["full","compact","winners","active_only"]){
            const r=plain(engine.score(c,m,Boolean(refill),method));
            if(method==="full"||method==="compact"){
              assert.deepEqual(r.pair,original.slice(0,c.width));assert.deepEqual(r.search,search);assert.deepEqual(r.combined,combined);
              counts[method+"_matches"]++;
            }else if(m>0&&(m&(m-1))===0 && JSON.stringify(r.combined)!==JSON.stringify(combined)){
              counts.low_cost_single_errors[(refill?"refill_":"drop_")+method]++;
            }
          }
        }
      }
    }
  }
  assert.equal(counts.states,528);summary.panels[name]=counts;
}
assert.equal(summary.panels.fresh.low_cost_single_errors.drop_winners,11);assert.equal(summary.panels.retained.low_cost_single_errors.drop_winners,30);
assert.equal(summary.panels.fresh.low_cost_single_errors.refill_active_only,6);assert.equal(summary.panels.retained.low_cost_single_errors.refill_active_only,15);
const bytes=JSON.stringify(summary,null,2)+"\n",out=path.join(here,"node-check.json");
if(process.argv.includes("--verify"))assert.equal(bytes,fs.readFileSync(out,"utf8"));else fs.writeFileSync(out,bytes);
process.stdout.write(bytes);
