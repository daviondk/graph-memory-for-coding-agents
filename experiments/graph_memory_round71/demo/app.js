const get = id => document.getElementById(id);
let scene, file, pins, active, grouped;
function rank(mask) {
  const values = new Map();
  scene.events.forEach(([den, paths], i) => {
    if (!(mask & (1 << i))) return;
    paths.forEach((p, pos) => {
      const current = values.get(p);
      values.set(p, [(current ? current[0] : 0) + 232792560 / den, i, -pos]);
    });
  });
  return [...values].sort((a,b) => b[1][0]-a[1][0] || b[1][1]-a[1][1] || b[1][2]-a[1][2]).map(x => x[0]);
}
function groupedLegal(mask) {
  return scene.blocks.every(b => !(mask & b) || (mask & b) === b);
}
function extremes(isGrouped) {
  let low = Infinity, high = 0, best, worst, absent = false, worlds = 0;
  for (let m=0; m<(1<<scene.events.length); m++) {
    if ((m & pins) !== pins || (isGrouped && !groupedLegal(m))) continue;
    worlds++;
    const pos = rank(m).indexOf(file) + 1;
    if (!pos) { absent = true; continue; }
    if (pos < low) {low = pos; best = m;}
    if (pos > high) {high = pos; worst = m;}
  }
  return {low, high, best, worst, absent, worlds};
}
function refresh() {
  [false,true].forEach((groupMode,i) => {
    const v = extremes(groupMode);
    const status = v.low > 3 ? 'Unreachable' : v.high <= 3 && !v.absent ? 'Guaranteed' : 'Possible';
    get('stat'+i).textContent = status+' in top 3';
    get('scope'+i).textContent = 'Rank when present: '+v.low+'–'+v.high+'. '+(v.absent ? 'Absence possible.' : 'Always present.')+' '+v.worlds+(v.worlds===1?' legal replay.':' legal replays.');
    for(const which of ['best','worst']) get(which+i).onclick = () => {active=v[which]; grouped=groupMode; refresh();};
  });
  get('indMode').setAttribute('aria-pressed',String(!grouped));
  get('grpMode').setAttribute('aria-pressed',String(grouped));
  const box=get('groups');
  box.replaceChildren();
  scene.blocks.forEach((bits,g) => {
    const panel=document.createElement('div'); panel.className='group';
    const head=document.createElement('div'); head.className='group-head';
    const name=document.createElement('b'); name.textContent='Group '+(g+1);
    const label=document.createElement('label');
    const lock=document.createElement('input'); lock.type='checkbox'; lock.checked=(pins & bits) === bits;
    lock.setAttribute('aria-label','Require group '+(g+1));
    lock.onchange=() => {if(lock.checked){pins|=bits; active|=bits;} else pins&=~bits; refresh();};
    label.append(lock,' Require group');
    head.append(name,label);
    if(grouped){
      const on=(active & bits)===bits, button=document.createElement('button');
      button.textContent=on?'Withdraw group':'Restore group'; button.disabled=!!(pins & bits);
      button.onclick=() => {active=on?active & ~bits:active | bits; refresh();}; head.append(button);
    }
    panel.append(head);
    scene.events.forEach(([,paths],j) => {
      const bit=1<<j; if(!(bits&bit)) return;
      const row=document.createElement('div'); row.className='source';
      const l=document.createElement('label'); const c=document.createElement('input');c.type='checkbox'; c.checked=!!(active&bit);
      c.disabled=grouped || !!(pins&bit); c.onchange=()=>{active^=bit;refresh();};
      l.append(c,' E'+scene.stamps[j]);const list=document.createElement('span'); list.className='paths';
      paths.forEach((p,i)=>{const a=document.createElement('span');a.textContent='F'+p;if(p===file)a.className='target';list.append(a,i+1===paths.length?'':' · ');});
      row.append(l,list);panel.append(row);
    });
    box.append(panel);
  });
  const order=rank(active), position=order.indexOf(file)+1;
  get('current').textContent='Top 3: '+(order.slice(0,3).map(p=>'F'+p).join(', ') || 'empty')+'. F'+file+(position ? ' ranks '+position+'.' : ' is absent.');
  get('validity').textContent=groupedLegal(active)?'This selection is legal under both policies.':'This selection splits a group. It is legal only under independent withdrawals.';
}
function initScene(i) {
  get('scene').value=String(i); scene=scenes[i]; file=scene.file; active=(1<<scene.events.length)-1; grouped=true; pins=0;
  scene.blocks.forEach((b,j)=>{if(scene.fixed & (1<<j))pins|=b;});
  get('file').replaceChildren(); [...new Set(scene.events.flatMap(e=>e[1]))].sort((a,b)=>a-b).forEach(p=>get('file').add(new Option('F'+p,p)));
  get('file').value=String(file); get('corpus').textContent=scene.corpus+' · '+scene.session; refresh();
}
scenes.forEach((s,i)=>get('scene').add(new Option(s.title,i)));
get('scene').onchange=()=>initScene(Number(get('scene').value));
get('file').onchange=()=>{file=Number(get('file').value);refresh();};
get('indMode').onclick=()=>{grouped=false;refresh();};
get('grpMode').onclick=()=>{scene.blocks.forEach(b=>{if(active&b)active|=b;});grouped=true;refresh();};
initScene(0);
