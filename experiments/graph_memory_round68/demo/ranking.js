/* Exact integer voting. Ranks are one-based positions in this state's full original file order. */
(function(root){
  "use strict";
  const scale=232792560;
  function vote(events){
    const values=new Map();
    for(let i=events.length-1;i>=0;i--){
      const e=events[i],weight=scale/e[1];
      if(!Number.isInteger(weight))throw new Error("Unrecognized search denominator");
      for(const path of e[2])values.set(path,(values.get(path)||0)+weight);
    }
    return [...values].sort((a,b)=>b[1]-a[1]).slice(0,2).map(item=>item[0]);
  }
  function displayOrder(c,pair,imports){
    const depth=Math.min(3,c.n),keep=Math.min(depth,c.h);
    const out=Array.from({length:keep},(_,i)=>i+1);
    const lifted=[...new Set([...pair,...imports])].slice(0,2);
    for(const p of lifted)if(out.length<depth)out.push(p);
    for(let p=c.h+1;out.length<depth;p++)if(!lifted.includes(p))out.push(p);
    return out;
  }
  function activeIndexes(c,mask,refill){
    const hot=[];
    for(let i=c.cold;i<c.events.length;i++)if(!(mask&(1<<(i-c.cold))))hot.push(i);
    const cold=refill?Array.from({length:Math.min(c.cold,3-hot.length)},(_,i)=>c.cold-Math.min(c.cold,3-hot.length)+i):[];
    return [...cold,...hot];
  }
  function score(c,mask,refill,record){
    const which=activeIndexes(c,mask,refill);
    const original=vote(c.events.slice(c.cold));
    const winner=new Set(original);
    const selected=which.filter(i=>record!=="active_only"||i>=c.cold).map(i=>{
      const e=c.events[i];
      if(record==="compact")return [e[0],e[1],c.compact[i]];
      if(record==="winners")return [e[0],e[1],e[2].filter(x=>winner.has(x))];
      return e;
    });
    const pair=vote(selected).slice(0,c.width);
    return {pair,search:displayOrder(c,pair,[]),combined:displayOrder(c,pair,c.imports),which};
  }
  const api={score,vote,activeIndexes,displayOrder};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;
  root.RetractionReplay=api;
})(typeof globalThis==="undefined"?this:globalThis);
