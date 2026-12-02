"""One append-only chronological replay, shared as immutable prefix snapshots."""
from contextlib import closing
from pathlib import Path
import sys
from threading import Lock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"incremental"))
from stream import Maintained


def prefix_api(path, db_api, case):
    state = Maintained()
    snapshots = []
    mutex = Lock()
    run, mode, token, last = case["window"]
    target = case["target"]
    # This exhibit uses the complete seven-event prefix of its identified session.
    with closing(db_api.open_read(path)) as db:
        sid = db.execute("SELECT id FROM session WHERE run=? AND token=?", (run,token)).fetchone()[0]
        start = db.execute("SELECT start FROM window WHERE session=? AND stop=?",(sid,last)).fetchone()[0]
        target_alias = db.execute("SELECT alias FROM file WHERE session=? AND raw=?",(sid,target)).fetchone()[0]
    assert start==1
    def reply(stop):
        nonlocal state
        if stop<1 or stop>last:
            raise ValueError(f"Choose a prefix between 1 and {last}")
        with mutex:
            try:
                while len(snapshots)<stop:
                    step=len(snapshots)+1
                    # Only read the newly arriving search for materialization. SQLite independently
                    # re-reads the active history below for the verification table, outside this index.
                    with closing(db_api.open_read(path)) as db:
                        width=db.execute("SELECT width FROM observation WHERE session=? AND seq=?",(sid,step)).fetchone()[0]
                        rows=db.execute("SELECT m.raw, f.alias FROM mention m JOIN file f ON f.session=m.session AND f.raw=m.raw WHERE m.session=? AND m.seq=? ORDER BY m.pos",(sid,step)).fetchall()
                        state.append((width,[r["raw"] for r in rows]))
                        w=db_api.get_window(db,sid,step,mode)
                        # The registered stream policy protects only the latest event.
                        w["masks"]=[1<<(step-1)]+[1<<i for i in range(step-1)]
                        active=db_api.ranking(db,w,w["full"])
                        place=next((r["rank"] for r in active if int(r["file"])==target),None)
                        answer=state.query(target) if target in state.ids else None
                        checked=[]
                        if answer is not None:
                            withdrawn=answer[2]
                            checked=db_api.ranking(db,w,w["full"]^withdrawn)[:3]
                            assert checked[1]["alias"]==target_alias
                    snapshots.append(dict(step=step,last=last,alias=target_alias,
                        received=[r["alias"] for r in rows], width=width, initial_rank=place, answer=answer,
                        rank_after=checked, cumulative_mentions=state.positions, distinct_files=len(state.ids),
                        previous_history_mentions=state.positions-len(rows)))
            except Exception:
                snapshots.clear()
                state=Maintained()
                raise
            return snapshots[stop-1]
    return reply
