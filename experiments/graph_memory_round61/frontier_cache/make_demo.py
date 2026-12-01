"""Generate a self-contained offline viewer from verified causal query states."""
import argparse
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
TEMPLATE = """<!doctype html>
<html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Когда перечитывать граф</title><style>
:root{color-scheme:light}*{box-sizing:border-box}body{max-width:780px;margin:5vh auto;padding:0 24px;color:#192f34;background:#faf9f5;font:17px/1.5 'Segoe UI',sans-serif}
h1,h2{line-height:1.2}h1{font-size:clamp(32px,6vw,52px);letter-spacing:-.04em}h2{font-size:21px;margin:26px 0 7px}fieldset{padding:0;border:0;margin:20px 0}label{display:block;font-weight:600;margin:8px 0}select,input{font:inherit;max-width:100%;padding:6px;color:inherit}select{width:100%}output{display:block;background:#e4efea;border-left:5px solid #197354;padding:16px;margin:14px 0;font-weight:600}small{color:#425a5e}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:7px;border-bottom:1px solid #ccd7d3}code{overflow-wrap:anywhere}input[type=range]{width:75%;vertical-align:middle}a{color:#146552}p{margin:8px 0}
</style><main><h1>Когда перечитывать граф</h1>
<p>Клиент хранит несколько файлов с точными оценками совместных изменений. Остальным файлам он назначает верхнюю границу. Запрос к серверу нужен, если один из них ещё может войти в первую восьмёрку.</p>
<label for="case">Наблюдавшийся запрос к TOML Kit</label>
<select id="case"><option>Восьмая оценка выше границы</option><option selected>Равные оценки и равные приоритеты</option><option>Конкурент с более высоким приоритетом</option></select>
<h2 id="path"></h2><p id="provenance"></p><table><thead><tr><th>Кандидат</th><th>Оценка</th><th>Приоритет</th><th>ID</th></tr></thead><tbody id="players"></tbody></table>
<fieldset id="change"><label for="priority">Проверить другой приоритет конкурента</label><input id="priority" type="range" min="0" max="10" step="1"><span id="value"></span></fieldset>
<output id="decision" aria-live="polite"></output><p id="observed"></p><p><small>Порядок определяется числом совместных изменений, затем недавней активностью, затем меньшим ID. Ползунок меняет только приоритет для проверки условия. Фактические байты и ответ исходного запуска показаны отдельно.</small></p>
<details><summary>Восемь пар из исходной выдачи</summary><code id="rank"></code></details></main>
<script>const cases=__CASES__;const select=document.getElementById('case'),slider=document.getElementById('priority');const el=id=>document.getElementById(id);
function render(reset){const e=cases[select.selectedIndex],k=e.kth,r=e.rivals_at_or_above_cutoff[0];if(reset)slider.value=r?r.priority:0;
 el('path').textContent=e.path;el('provenance').textContent='Префикс из '+e.append_prefix+' событий · '+e.record_bytes+' байт в записи · Git '+e.commit.slice(0,10);
 el('players').replaceChildren();const rows=[['Восьмой известный файл',k.score,k.priority,k.id],r?['Конкурент','≤ '+r.upper,slider.value,r.id]:['Все прочие','≤ '+e.upper,'—','—']];
 for(const row of rows){const tr=document.createElement('tr');for(const v of row){const cell=document.createElement('td');cell.textContent=v;tr.appendChild(cell)}el('players').appendChild(tr)}
 el('change').hidden=!r;el('value').textContent=slider.value;
 const safe=e.upper<k.score||(r&&e.upper===k.score&&(Number(slider.value)<k.priority||(Number(slider.value)===k.priority&&r.id>k.id)));
 el('decision').textContent=safe?'Можно вернуть точный top-8 из памяти клиента.':'Требуется заново запросить граничные оценки у сервера.';
 el('observed').textContent='В исходном запуске передано '+(e.request_bytes+e.reply_bytes)+' байт. Без кеша тот же запрос и ответ заняли '+e.uncached_bytes+' байт.';
 el('rank').textContent=e.rank.map(pair=>'('+pair.join(', ')+')').join(' ')}
 select.addEventListener('change',()=>render(true));slider.addEventListener('input',()=>render(false));render(true);
</script></html>"""

ENGLISH = {'Когда перечитывать граф': 'When to query the graph again', 'Клиент хранит несколько файлов с точными оценками совместных изменений. Остальным файлам он назначает верхнюю границу. Запрос к серверу нужен, если один из них ещё может войти в первую восьмёрку.': 'The client stores exact co-change counts for the leading files and an upper bound for each remaining competitor. It asks the server for fresh scores when a competitor could enter the top eight.', 'Наблюдавшийся запрос к TOML Kit': 'Recorded TOML Kit query', 'Восьмая оценка выше границы': 'The eighth score clears the bound', 'Равные оценки и равные приоритеты': 'Tied scores and equal priorities', 'Конкурент с более высоким приоритетом': 'A competitor with higher priority', 'Кандидат': 'Candidate', 'Оценка': 'Score', 'Приоритет': 'Priority', 'Проверить другой приоритет конкурента': 'Try a different priority for the competitor', 'Порядок определяется числом совместных изменений, затем недавней активностью, затем меньшим ID. Ползунок меняет только приоритет для проверки условия. Фактические байты и ответ исходного запуска показаны отдельно.': 'Files are ordered by co-change count, then by recent activity and finally by smaller ID. The slider changes the competitor’s priority to test the read decision. The byte counts and ranking below come from the original run.', 'Восемь пар из исходной выдачи': 'Eight (file ID, score) pairs from the recorded query', 'Префикс из ': 'Prefix of ', ' событий · ': ' events · ', ' байт в записи · Git ': ' bytes in cache record · Git ', 'Восьмой известный файл': 'Eighth known file', 'Конкурент': 'Competitor', 'Все прочие': 'All other files', 'Можно вернуть точный top-8 из памяти клиента.': 'The client can return the exact top eight from memory.', 'Требуется заново запросить граничные оценки у сервера.': 'The client must ask the server for fresh boundary scores.', 'В исходном запуске передано ': 'The recorded query transferred ', ' байт. Без кеша тот же запрос и ответ заняли ': ' bytes. Without a cache the same exchange used ', ' байт.': ' bytes.'}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    examples=json.loads((HERE/"examples.json").read_bytes())
    # This focused one-rival control is only rendered for examples with at most one cutoff challenger.
    assert all(len(e["rivals_at_or_above_cutoff"])<=1 for e in examples)
    html=TEMPLATE.replace("__CASES__",json.dumps(examples,ensure_ascii=True).replace("<","\\u003c"))
    en = html.replace('lang="ru"','lang="en"')
    for original, translation in sorted(ENGLISH.items(),key=lambda item:-len(item[0])):
        assert original in html
        en = en.replace(original,translation)
    alternatives = ((html,"demo.html","demo-en.html","English"),(en,"demo-en.html","demo.html","Русский"))
    for source,name,target,label in alternatives:
        content = source.replace("<main>",f'<main><nav><a href="{target}">{label}</a></nav>')
        if args.verify:
            assert (HERE/name).read_text(encoding="utf-8") == content
        else:
            (HERE/name).write_bytes(content.encode())
if __name__=="__main__":
    main()
