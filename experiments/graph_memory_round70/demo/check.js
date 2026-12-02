// Exhaust every mandatory mask and every legal replay. The BigInt oracle ranks
// literal event subsets and records conditional extrema without using witnesses.
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm"),assert=require("node:assert/strict");
const root=__dirname,html=fs.readFileSync(path.join(root,"pinned-reachability.html"),"utf8");
const panels=JSON.parse(html.match(/<script id="evidence" type="application\/json">([\s\S]*?)<\/script>/)[1]);
const ctx={module:{exports:{}}};
vm.runInNewContext(html.split("<script>")[1].split("const data=JSON.parse")[0],ctx);
const api=ctx.module.exports;
function specific(events,m){
  const scale=events.reduce((a,e)=>a*BigInt(e[1]),1n),scores=new Map();
  for(let i=0;i<events.length;i++) if(m&(1<<i)){
    const [id,n,files]=events[i];
    files.forEach((f,j)=>scores.set(f,[(scores.get(f)?.[0]??0n)+scale/BigInt(n),id,j]));
  }
  const order=[...scores].sort((a,b)=>{
    const [s,t,i]=a[1],[u,v,j]=b[1];
    return s===u?v-t||i-j:s>u?-1:1;
  }).map(([f])=>f);
  return {order,latest:order.map(f=>scores.get(f)[1]),positions:new Map(order.map((f,i)=>[f,i+1]))};
}
function setOf(e,m){return new Set(e.filter((_,i)=>m&(1<<i)).map(v=>v[0]));}
function maskOf(e,ids){return e.reduce((m,v,i)=>ids.includes(v[0])?m|(1<<i):m,0);}
const results={};
for(const [panel,data] of Object.entries(panels)){
  const n={episodes:Object.keys(data.bank).length,windows:0,pinSets:0,legalReplays:0,
    rankedMasks:0,fileConditions:0,conditionalPairs:0,statusChecks:0};
  for(const seq of Object.values(data.bank)){
    for(let end=1;end<=seq.length;end++) for(let size=1;size<=Math.min(16,end);size++){
      const e=seq.slice(end-size,end),files=[...new Set(e.flatMap(v=>v[2])),0];
      const total=1<<e.length,full=total-1,rankings=[];
      assert(e.length<=9&&!e.some(x=>x[2].includes(0)));
      n.windows++;
      for(let m=0;m<total;m++){
        const v=specific(e,m);
        assert.deepEqual(Array.from(api.vote(e,setOf(e,m)).rows,x=>x[0]),v.order);
        rankings.push(v);n.rankedMasks++;
      }
      for(let p=0;p<total;p++){
        n.pinSets++;
        const pins=setOf(e,p),free=full^p,obs=new Map();
        let possible=0;
        for(let z=free;;z=(z-1)&free){
          const v=rankings[z|p];possible++;n.legalReplays++;
          v.order.forEach((f,i)=>{
            let a=obs.get(f);if(!a){a={low:Infinity,high:0,seen:0,latest:new Map()};obs.set(f,a);}
            a.seen++;a.low=Math.min(a.low,i+1);a.high=Math.max(a.high,i+1);
            const key=v.latest[i],old=a.latest.get(key)||[Infinity,0];
            old[0]=Math.min(old[0],i+1);old[1]=Math.max(old[1],i+1);a.latest.set(key,old);
          });
          if(!z) break;
        }
        for(const f of files){
          n.fileConditions++;
          const a=obs.get(f),rows=api.witnesses(e,f,pins);
          assert.equal(rows.length,a?.latest.size??0);
          for(const row of rows){
            n.conditionalPairs++;
            assert.deepEqual([row.rank,row.worstRank],a.latest.get(row.id));
            for(const [ids,rnk] of [[row.kept,row.rank],[row.worstKept,row.worstRank]]){
              const m=maskOf(e,ids),v=rankings[m];
              assert.equal(m&p,p);assert.equal(v.positions.get(f),rnk);assert.equal(v.latest[rnk-1],row.id);
            }
          }
          for(let k=1;k<=5;k++){
            n.statusChecks++;
            const v=api.range(e,f,pins,k,rows),absent=(a?.seen??0)<possible;
            const expected=!a||a.low>k?"Unreachable":!absent&&a.high<=k?"Guaranteed":"Possible";
            assert.equal(v.low?.rank,a?.low);assert.equal(v.high?.worstRank,a?.high);
            assert.equal(v.absent,absent);assert.equal(v.state,expected);
          }
        }
      }
    }
  }
  results[panel]=n;
  console.log(panel,n.windows,n.pinSets,n.legalReplays,n.statusChecks);
}
const output=path.join(root,"enumeration.json");
if(process.argv.includes("--verify")) assert.deepEqual(JSON.parse(fs.readFileSync(output)),results);
else fs.writeFileSync(output,JSON.stringify(results,null,2)+"\n");
