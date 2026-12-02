// Compare the actual functions embedded in the HTML with literal BigInt voting
// on every intervention. No hand-picked file or prefix depth is excluded.
const fs=require("fs"),path=require("path"),vm=require("vm"),assert=require("assert");
const root=__dirname,html=fs.readFileSync(path.join(root,"file-reachability.html"),"utf8");
const raw=html.match(/<script id="evidence" type="application\/json">([\s\S]*?)<\/script>/)[1];
const data=JSON.parse(raw);
const actual=html.split("<script>")[1].split("const data=JSON.parse")[0];
const context={module:{exports:{}}};
vm.runInNewContext(actual,context);
const code=context.module.exports;
function oracle(events,mask) {
 const scale=events.reduce((a,e)=>a*BigInt(e[1]),1n), votes=new Map();
 for(let i=0;i<events.length;i++) if(mask & (1<<i)) {
  const [id,n,files]=events[i];
  for(let j=0;j<files.length;j++){
   const f=files[j],score=(votes.get(f)?.[0]??0n)+scale/BigInt(n);
   votes.set(f,[score,id,j]);
  }
 }
 return [...votes].sort((a,b)=>{
  const [s,t,i]=a[1],[u,v,j]=b[1];
  return s===u?v-t||i-j:s>u?-1:1;
 }).map(row=>row[0]);
}
const totals={};
for(const [panel,source] of Object.entries(data)) {
 const n={episodes:Object.keys(source.bank).length,uniqueWindows:0,masks:0,candidateWindows:0,perLatest:0};
 for (const sequence of Object.values(source.bank)) {
  const files=[...new Set(sequence.flatMap(e=>e[2]))];
  for(let end=1;end<=sequence.length;end++) for(let size=1;size<=Math.min(16,end);size++) {
   const events=sequence.slice(end-size,end),min=new Map(),per=new Map();
   assert(events.length<=10);
   n.uniqueWindows++;
   for(let mask=0;mask<2**events.length;mask++) {
    const active=new Set(events.filter((_,i)=>mask & (1<<i)).map(e=>e[0]));
    const ranks=oracle(events,mask);
    assert.deepStrictEqual(Array.from(code.ranking(events,active).rows,x=>x[0]),ranks);
    n.masks++;
    ranks.forEach((f,i)=>{
     const last=events.filter(([id,,ps])=>active.has(id)&&ps.includes(f)).at(-1)[0],k=f+"/"+last;
     min.set(f,Math.min(min.get(f)??Infinity,i+1));
     per.set(k,Math.min(per.get(k)??Infinity,i+1));
    });
   }
   for(const f of files) {
    n.candidateWindows++;
    const steps=code.certificates(events,f),best=code.bestStep(steps);
    assert.strictEqual(best?.rank,min.get(f));
    for(let depth=1;depth<=5;depth++) assert.strictEqual(Boolean(best&&best.rank<=depth),(min.get(f)??Infinity)<=depth);
    for(const s of steps) {
     n.perLatest++;
     assert.strictEqual(s.rank,per.get(f+"/"+s.id));
     const set=new Set(s.active),mask=events.reduce((a,e,i)=>a+(set.has(e[0])?2**i:0),0);
     const r=oracle(events,mask);
     assert.deepStrictEqual(Array.from(s.before),r.slice(0,r.indexOf(f)));
     assert.strictEqual(r.indexOf(f)+1,s.rank);
    }
   }
  }
 }
 totals[panel]=n;
}
const target=path.join(root,"enumeration.json");
if(process.argv.includes("--verify")) assert.deepStrictEqual(JSON.parse(fs.readFileSync(target,"utf8")),totals);
else fs.writeFileSync(target,JSON.stringify(totals,null,2)+"\n");
console.log(totals);
