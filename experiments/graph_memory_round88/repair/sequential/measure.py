"""Blinded sequential search and paired edit generation for the registered cohort."""
from pathlib import Path
import argparse
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from intervention import BASE, EXP, blind, choices, h, persist, read, slots_for
from produce import previous

HERE=Path(__file__).resolve().parent
TASKS=read(HERE/'tasks.json')
ARMS=('DefinitionFlat','DefinitionStatic','Direct')
FILES=('PROTOCOL_RU.md','tasks.json','measure.py','hardware.json','screen.json.gz','proposals.json.gz','calls.json.gz')
METHOD_FILES=(BASE/'generate.py',BASE/'source.py',HERE.parent/'intervention.py',EXP/'graph_memory_round87/ranking/results.json',
              EXP/'graph_memory_round86/adaptive_read/predict.py',EXP/'graph_memory_round64/solver/solve.py')


def groups_for(files,defs,term):
    count={}
    for key,d in defs.items():
        n=sum(files[d['path']][i-1].casefold().count(term.casefold()) for i in d['lines'])
        if n:
            count[key]=n
    return sorted(count,key=lambda k:(-count[k],k))[:8]


def scene(task):
    return blind.scene(task)


def screen(engine,task,local_scene):
    raw,files,defs,rank,order,menu,_=local_scene
    first=menu[0]
    opening=order[0]
    found=groups_for(files,defs,first)
    anchor=defs[opening]
    snippet='\n'.join(f"{i}|{files[anchor['path']][i-1]}" for i in anchor['lines'])
    options='\n'.join(f'{letter} {term}' for letter,term in zip(previous.LET,menu))
    header=(f"User-reported behavior: {task['issue']}\nFirst literal search: {first}\nReturned definitions: "
            +', '.join(found)+f"\nOpened {opening}:\n")
    key,reply=engine.call(task['id'],'plan',[header,engine.tok(snippet)[:200],
              '\nSearch menu; select three options for follow-up searches:\n'+options],
              'root ::= [A-R] "," [A-R] "," [A-R]',12)
    terms=list(dict.fromkeys([first]+blind.selections(reply,menu)+menu))[:3]
    assert len(terms)==3
    return evidence(task,local_scene,key,terms),dict(first=first,first_results=found,menu=menu,plan=key)


def evidence(task,local_scene,key,terms):
    raw,files,defs,rank,order,menu,_=local_scene
    by_file={}
    for k in order[1:]:
        by_file.setdefault(defs[k]['path'],k)
    return dict(anchor=order[0],anchor_file=defs[order[0]]['path'],direct=order[1],terms=terms,
        definition_groups=[groups_for(files,defs,w) for w in terms],file_groups=[blind.search(files,w) for w in terms],
        first_other_by_file=by_file,planner_prompt=key,source_sha={k:h(s) for k,s in raw.items()})


def plan_pick(records):
    diff=[k for k,r in records.items() if r['chosen']['DefinitionFlat']['second']!=r['chosen']['DefinitionStatic']['second']]
    return sorted(diff,key=lambda n:h(n+'|sequential88'))[:4]


def edit(engine,task,state,rec):
    raw,files,defs,rank,order,menu,_=state
    name=task['id']
    ev=rec['evidence']
    windows={}
    arms={}
    order=sorted(ARMS,key=lambda a:h(name+'|seq88|'+a))
    for arm in order:
        pick=rec['chosen'][arm]
        second=pick['second']
        for k in (ev['anchor'],second):
            if k in windows:
                continue
            d=defs[k]
            used=0
            lines=[]
            for i in d['lines']:
                tokens=engine.tok(f"{i}|{files[d['path']][i-1]}\n")
                if used+len(tokens)>780:
                    break
                used+=len(tokens)
                lines.append(i)
            windows[k]=lines
        keys,slots=slots_for(name,second,ev['anchor'],windows)
        header='User-reported behavior: '+task['issue']+'\nThree literal searches in order: '+', '.join(ev['terms'])+'\nOriginal source windows:\n'
        parts=[header]
        for label,k in zip('AB',keys):
            path,ids=slots[label]
            parts.append(f'\n{label} {k}\n')
            parts.extend(f'{i}|{files[path][i-1]}\n' for i in ids)
        key,reply=engine.call(name,'edit',parts,previous.EDIT_GRAMMAR,512)
        edits,status=blind.translate(reply,slots,raw)
        arms[arm]=dict(**pick,prompt=key,windows=keys,edits=edits,status=status)
    return dict(windows=windows,arms=arms,order=order)


def collect():
    assert not (HERE/'seal.json').exists()
    sys.path.insert(0,str(EXP/'graph_memory_round64/solver'))
    import solve as local
    previous.HERE=HERE
    class NoLog:
        def __truediv__(self,key):
            assert key=='runtime.log'
            return Path(os.devnull)
    local.HERE=NoLog()
    records={}
    proposals={}
    with local.local() as hw:
        engine=previous.Inference(local)
        if not (HERE/'hardware.json').exists():
            persist(HERE/'hardware.json',dict(**hw,python=sys.version,seed=previous.SEED,cache_prompt=False))
        states={}
        for task in TASKS:
            name=task['id']
            states[name]=scene(task)
            ev,first=screen(engine,task,states[name])
            chosen,ranks=choices(ev)
            records[name]=dict(first=first,evidence=ev,chosen={a:chosen[a] for a in ARMS},definition_rank=ranks['definition'])
            print(name,'screen',flush=True)
        picked=plan_pick(records)
        persist(HERE/'screen.json.gz',dict(records=records,picked=picked))
        lookup={t['id']:t for t in TASKS}
        for name in picked:
            proposals[name]=edit(engine,lookup[name],states[name],records[name])
            print(name,'edited',flush=True)
        calls=engine.calls
    persist(HERE/'proposals.json.gz',proposals)
    persist(HERE/'calls.json.gz',calls)
    persist(HERE/'seal.json',dict(files={f:h((HERE/f).read_bytes()) for f in FILES},
                       inputs={p.relative_to(EXP).as_posix():h(p.read_bytes()) for p in METHOD_FILES}))
    journal=HERE/'.calls.jsonl'
    if journal.exists(): journal.unlink()
    verify(False)


def verify(source):
    seal=read(HERE/'seal.json')
    assert set(seal['files'])==set(FILES) and all(h((HERE/f).read_bytes())==v for f,v in seal['files'].items())
    assert all(h((EXP/f).read_bytes())==v for f,v in seal['inputs'].items())
    screen_data=read(HERE/'screen.json.gz')
    screen_rows=screen_data['records']
    picks=screen_data['picked']
    assert len(TASKS)==len(screen_rows)==13 and picks==plan_pick(screen_rows)
    calls=read(HERE/'calls.json.gz')
    proposals=read(HERE/'proposals.json.gz')
    assert set(picks)==set(proposals)
    used=set()
    for task in TASKS:
        name=task['id']
        r=screen_rows[name]
        ev=r['evidence']
        first=r['first']
        key=first['plan']
        reply=calls[key]['reply']
        assert calls[key]['budget']==1280
        used.add(key)
        menu=first['menu']
        terms=list(dict.fromkeys([menu[0]]+blind.selections(reply,menu)+menu))[:3]
        assert ev['terms']==terms and first['first_results']==ev['definition_groups'][0]
        if source:
            state=scene(task)
            assert evidence(task,state,key,terms)==ev
        changed,ranks=choices(ev)
        assert r['chosen']=={a:changed[a] for a in ARMS} and r['definition_rank']==ranks['definition']
        if name in proposals:
            pr=proposals[name]
            for a,x in pr['arms'].items():
                assert x['second']==changed[a]['second']
                order,slots=slots_for(name,x['second'],ev['anchor'],pr['windows'])
                assert order==x['windows']
                call=calls[x['prompt']]
                assert call['budget']==2400
                used.add(x['prompt'])
                if source:
                    assert blind.translate(call['reply'],slots,state[0])==(x['edits'],x['status'])
    assert set(calls)==used and all(c['cached']==0 for c in calls.values())
    print('Checked',len(TASKS),'screened,',len(picks),'selected,',len(calls),'physical calls')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group(required=True)
    for option in ('collect','verify','source'):
        mode.add_argument('--'+option,action='store_true')
    args=cli.parse_args()
    if not __debug__:
        cli.error('requires assertions')
    collect() if args.collect else verify(args.source)
