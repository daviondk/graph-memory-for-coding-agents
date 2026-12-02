// Recompute ranks and cardinality minima directly with BigInt at every intervention.
const assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),zlib=require("node:zlib");
function read(dir,name) {
  const b=fs.readFileSync(path.join(dir,name));
  return JSON.parse(name.endsWith(".gz")?zlib.gunzipSync(b):b);
}
function examine(events,k,rows) {
  const coefficient=events.reduce((a,e)=>a*BigInt(e[1]),1n);
  const minima=new Map(),fixed=new Map(),ranks=new Map();
  for(let m=0;m<2**events.length;m++) {
    const score=new Map(),name=[];
    for (let b=0;b<events.length;b++) {
      if (!(m&(2**b))) continue;
      const [id,den,files]=events[b];
      name.push(id);
      files.forEach((f,pos)=>{
        const prior=score.get(f)?.[0]??0n;
        score.set(f,[prior+coefficient/BigInt(den),id,pos]);
      });
    }
    const ordered=[...score].sort((a,b)=>{
      const [x,t,i]=a[1],[y,u,j]=b[1];
      return x===y ? u-t||i-j : x>y ? -1 : 1;
    });
    const winners=new Set(ordered.slice(0,k).map(([f])=>f));
    ranks.set(name.join(","),winners);
    winners.forEach(f=>{
      const key=f+"/"+score.get(f)[1];
      minima.set(f,Math.min(minima.get(f)??Infinity,name.length));
      fixed.set(key,Math.min(fixed.get(key)??Infinity,name.length));
    });
  }
  assert.deepEqual([...minima.keys()].sort((a,b)=>a-b),Object.keys(rows).map(Number).sort((a,b)=>a-b));
  for (const [file,record] of Object.entries(rows)) {
    const f=Number(file);
    assert.equal(record.exact.length,minima.get(f));
    for (const key of ["canonical","exact","greedy"]) assert.ok(ranks.get(record[key].join(",")).has(f));
    for (const s of record.by_latest) {
      assert.equal(s.exact.length,fixed.get(f+"/"+s.latest));
      for (const key of ["canonical","exact","greedy"]) assert.ok(ranks.get(s[key].join(",")).has(f));
    }
  }
  return {masks:ranks.size,targets:minima.size,fixed:fixed.size};
}
const root=__dirname,panels=read(root,"inputs.json"),raw=read(root,"certificates.json.gz"),proof={};
for(const [corpus,meta] of Object.entries(panels)) {
  const sequences=read(path.join(root,".."),meta.file);
  const total={masks:0,targets:0,fixed:0,windows:0};
  for(const [ep,events] of Object.entries(sequences)) for(let end=1;end<=events.length;end++) {
    const stats=examine(events.slice(Math.max(0,end-16),end),3,raw[corpus][ep+"|"+end]);
    for(const key of Object.keys(stats)) total[key]+=stats[key];
    total.windows++;
  }
  proof[corpus]=total;
}
if(process.argv.includes("--verify")) assert.deepEqual(proof,read(root,"independent.json"));
else fs.writeFileSync(path.join(root,"independent.json"),JSON.stringify(proof,null,2)+"\n");
console.log(proof);
