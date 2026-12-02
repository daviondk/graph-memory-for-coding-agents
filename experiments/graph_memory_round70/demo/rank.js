// Positive integer units reproduce event-uniform votes with exact chronological tie breaks.
function gcd(a,b){while(b)[a,b]=[b,a%b];return a;}
function fraction(n,d){const g=gcd(n,d);return d===g?String(n/g):(n/g)+"/"+(d/g);}
function vote(events,active){
  const scale=events.reduce((a,e)=>a/gcd(a,e[1])*e[1],1);
  const score=new Map();
  for(let i=events.length-1;i>=0;i--){
    const [id,n,files]=events[i];
    if(active.has(id)) for(const f of files) score.set(f,(score.get(f)||0)+scale/n);
  }
  const rows=[...score].sort((a,b)=>b[1]-a[1]);
  if(!Number.isSafeInteger(scale)||rows.some(row=>!Number.isSafeInteger(row[1]))) throw Error("Vote scale overflow");
  return {scale,rows};
}
function witnesses(events,file,pins){
  let latestRequired=-1;
  for(let i=0;i<events.length;i++) if(pins.has(events[i][0])&&events[i][2].includes(file)) latestRequired=i;
  const support=new Set(pins);
  const against=new Set(events.filter(e=>pins.has(e[0])||!e[2].includes(file)).map(e=>e[0]));
  const rows=[];
  for(let i=0;i<events.length;i++){
    const [id,,files]=events[i];
    if(!files.includes(file)) continue;
    support.add(id);
    if(i<latestRequired) continue;
    const kept=events.filter(e=>support.has(e[0])).map(e=>e[0]);
    const ranking=vote(events,support).rows;
    const index=ranking.findIndex(r=>r[0]===file),score=ranking[index][1];
    const ahead=ranking.slice(0,index);
    const adverse=new Set(against);
    adverse.add(id);
    const worstKept=events.filter(e=>adverse.has(e[0])).map(e=>e[0]);
    const worstRank=vote(events,adverse).rows.findIndex(r=>r[0]===file)+1;
    rows.push({id,kept,rank:index+1,higher:ahead.filter(r=>r[1]>score).map(r=>r[0]),
      tied:ahead.filter(r=>r[1]===score).map(r=>r[0]),worstKept,worstRank});
  }
  return rows;
}
function best(rows){return rows.reduce((a,r)=>a===null||r.rank<a.rank?r:a,null);}
function worst(rows){return rows.reduce((a,r)=>a===null||r.worstRank>a.worstRank?r:a,null);}
function range(events,file,pins,k,rows=witnesses(events,file,pins)){
  const low=best(rows),high=worst(rows);
  const absent=!events.some(([id,,files])=>pins.has(id)&&files.includes(file));
  const state=!low||low.rank>k?"Unreachable":!absent&&high.worstRank<=k?"Guaranteed":"Possible";
  return {low,high,absent,state};
}
if(typeof module!=="undefined") module.exports={vote,witnesses,best,worst,range};
