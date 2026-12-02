// Execute pinned author TypeScript modules on Node 24, stripping types only.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { pathToFileURL } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';
import { createHash } from 'node:crypto';

const request = JSON.parse(readFileSync(0, 'utf8'));
const root = process.argv[2];
const paths = ['eval/runner/input.ts', 'eval/runner/score.ts',
    'eval/runner/adapters/grep.ts','eval/runner/adapters/bm25.ts',
    ...['search-index','search-layer','stemmer','synonyms','cjk-segmenter'].map(k => 'src/state/'+k+'.ts')];
writeFileSync(join(root, 'package.json'), '{"type":"module"}');
for (const rel of paths) {
    const dest = join(root, rel.replace(/\.ts$/,'.js'));
    mkdirSync(dirname(dest),{recursive:true});
    writeFileSync(dest,stripTypeScriptTypes(request.modules[rel]));
}
const load = name => import(pathToFileURL(join(root,'eval/runner',name)));
const { grepAdapter } = await load('adapters/grep.js');
const { bm25Adapter } = await load('adapters/bm25.js');
const { scoreQuestion } = await load('score.js');
const out = {};
for (const question of request.inputs.questions) {
    const opaque = id => 'session_'+createHash('sha256').update(JSON.stringify([question.id,id])).digest('hex').slice(0,24);
    const original = new Map(request.inputs.sessions.map(s => [opaque(s.id),s.id]));
    const docs = request.inputs.sessions.map(s=>({...s,id:opaque(s.id)}));
    const item = {};
    for (const [name,adapter] of [['Grep',grepAdapter],['BM25',bm25Adapter]]) {
        const state = await adapter.init(docs,{});
        item[name] = (await adapter.query(question.question,state,5)).map(r=>original.get(r.sessionId));
    }
    if (request.labels) {
        const q = {...question,...request.labels[question.id]};
        q.goldSessionIds = q.goldSessionIds.map(opaque);
        const scores = {};
        for (const [name,ranks] of Object.entries(request.ranks[question.id])) {
            scores[name] = {};
            for (const k of [1,5]) {
                const rows=ranks.map(sequence=>scoreQuestion(q,sequence.map(id=>({sessionId:opaque(id)})),k,name,0));
                scores[name][k]=rows.map(r=>[r.hit,r.precisionAtK,r.recallAtK,r.recallAllAtK,r.returnedCount]);
            }
        }
        item.scores=scores;
    }
    out[question.id]=item;
}
console.log(JSON.stringify(out));
