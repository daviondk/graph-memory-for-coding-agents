// All weights are strictly positive and uniform within each search receipt.
function gcd(a,b) { while(b) [a,b]=[b,a%b]; return a; }
function ranking(events, selected) {
  const scale=events.reduce((a,e)=>a/gcd(a,e[1])*e[1],1);
  const scores=new Map();
  for(let i=events.length-1;i>=0;i--) {
    if(!selected.has(events[i][0])) continue;
    for (const p of events[i][2]) scores.set(p,(scores.get(p)||0)+scale/events[i][1]);
  }
  const rows=[...scores].sort((a,b)=>b[1]-a[1]);
  if(!Number.isSafeInteger(scale)||rows.some(row=>!Number.isSafeInteger(row[1]))) throw Error("Unsafe vote scale");
  return {scale,rows};
}
function certificates(events,file) {
  let common=null;
  const active=[],steps=[];
  for(const [id,,paths] of events) {
    const position=paths.indexOf(file);
    if(position<0) continue;
    const current=new Set(paths);
    common=common===null?current:new Set([...common].filter(p=>current.has(p)));
    active.push(id);
    const before=paths.slice(0,position).filter(p=>common.has(p));
    steps.push({id,active:[...active],before,rank:before.length+1});
  }
  return steps;
}
function bestStep(steps) {
  return steps.reduce((best,s)=>!best||s.rank<best.rank?s:best,null);
}
function fraction(n,d) {
  const k=gcd(n,d);return d===k?String(n/k):String(n/k)+"/"+String(d/k);
}
if(typeof module!=="undefined") module.exports={ranking,certificates,bestStep};
