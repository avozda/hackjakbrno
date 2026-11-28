"""Write data/leftovers/review.html: check each synthetic after photo and correct its labels.

    .venv/bin/python -m app.scripts.review_afters && open data/leftovers/review.html

Image generators don't follow "leave 25 %" exactly. For every pair, look at before/after, set the
fraction left to what the AFTER image really shows (or mark the pair unusable), then press
"Download labels.csv" and replace data/leftovers/labels.csv with the downloaded file.
Progress is kept in the browser while you work.
"""

from __future__ import annotations

import json
import os

from app.scripts.leftover_pairs import FIELDS, LABELS, OUT, read_labels

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Leftover labels</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1d2433;--muted:#5d6778;--line:#dde1e7;--accent:#1f6feb;--warn:#b26a00;--bad:#c62828}
@media (prefers-color-scheme:dark){:root{--bg:#12151b;--card:#1b2029;--ink:#e6e9ef;--muted:#9aa4b5;--line:#2c3340;--accent:#58a6ff;--warn:#e3a43b;--bad:#ff7b72}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}
header{position:sticky;top:0;z-index:2;background:var(--card);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
header h1{font-size:16px;margin:0}button{font:inherit;padding:6px 14px;border-radius:8px;border:1px solid var(--line);background:var(--accent);color:#fff;cursor:pointer}
button.ghost{background:transparent;color:var(--ink)}select{font:inherit;padding:5px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
main{max-width:1200px;margin:0 auto;padding:16px;display:grid;gap:16px}
.pair{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.pair.bad{opacity:.55}.head{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.id{font-weight:600;word-break:break-all}.tag{font-size:12px;color:var(--muted)}
.imgs{display:grid;grid-template-columns:1fr 1fr;gap:8px}.imgs figure{margin:0}.imgs img{width:100%;border-radius:8px;cursor:zoom-in;background:var(--line)}
figcaption{font-size:12px;color:var(--muted)}
table{width:100%;border-collapse:collapse;margin-top:8px}td,th{padding:4px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{font-size:12px;color:var(--muted);font-weight:500}input[type=number]{width:72px;font:inherit;padding:3px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
input[type=text]{width:100%;font:inherit;padding:4px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.changed{outline:2px solid var(--warn)}.q button{padding:2px 6px;margin-right:2px;background:transparent;color:var(--ink);font-size:12px}
#zoom{position:fixed;inset:0;background:rgba(0,0,0,.85);display:none;align-items:center;justify-content:center;z-index:5}#zoom img{max-width:96vw;max-height:96vh}
@media (max-width:640px){.imgs{grid-template-columns:1fr}}
</style></head><body>
<header><h1>Leftover labels</h1><span id="count" class="tag"></span>
<label class="tag">Show <select id="filter"><option value="all">all</option><option value="todo">unchecked</option><option value="bad">unusable</option></select></label>
<button id="dl">Download labels.csv</button><button class="ghost" id="reset">Reset local edits</button></header>
<main id="list"></main><div id="zoom"><img alt=""></div>
<script>
const FIELDS = __FIELDS__;
const ROWS = __ROWS__;
const KEY = 'leftover-labels-v1';
let edits = {};
try { edits = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(edits)); } catch {} render(); };
const k = (r) => r.pair_id + '#' + r.item_index;
const val = (r, f) => (edits[k(r)] && f in edits[k(r)]) ? edits[k(r)][f] : r[f];
const pairs = {};
for (const r of ROWS) (pairs[r.pair_id] ||= []).push(r);
const set = (r, f, v) => { (edits[k(r)] ||= {})[f] = v; };
function render() {
  const list = document.getElementById('list'); list.innerHTML = '';
  const filter = document.getElementById('filter').value; let checked = 0;
  for (const [id, rows] of Object.entries(pairs)) {
    const usable = val(rows[0], 'usable'); if (usable) checked++;
    if (filter === 'todo' && usable) continue; if (filter === 'bad' && usable !== 'no') continue;
    const el = document.createElement('section'); el.className = 'pair' + (usable === 'no' ? ' bad' : '');
    const wrong = rows[0].scenario === 'wrong_tray';
    el.innerHTML = `<div class="head"><div><div class="id">${id}</div><div class="tag">${rows[0].scenario} · ${rows[0].generator}${wrong ? ' · different meal: expect same_tray=false, no labels' : ''}</div></div>
      <div><label><input type="radio" name="u-${id}" value="yes" ${usable==='yes'?'checked':''}> usable</label>
      <label><input type="radio" name="u-${id}" value="no" ${usable==='no'?'checked':''}> unusable</label></div></div>
      <div class="imgs"><figure><img loading="lazy" src="../../${rows[0].before}"><figcaption>before</figcaption></figure>
      <figure><img loading="lazy" src="../../${rows[0].after}"><figcaption>after</figcaption></figure></div>
      ${wrong ? '' : `<table><tr><th>#</th><th>item (menu name / on tray)</th><th>kind</th><th>asked</th><th>fraction left in AFTER</th></tr>${rows.map(r => {
        const v = val(r, 'label_fraction_left');
        return `<tr><td>${r.item_index}</td><td>${r.recipe}${r.visual !== r.recipe ? `<br><span class="tag">on tray: ${r.visual}</span>` : ''}</td><td class="tag">${r.kind}</td>
        <td>${r.requested_fraction_left}</td><td class="q"><input type="number" min="0" max="1" step="0.05" value="${v}" data-i="${r.item_index}" class="${String(v)!==String(r.requested_fraction_left)?'changed':''}">
        ${[0,.25,.5,.75,1].map(q => `<button data-i="${r.item_index}" data-q="${q}">${q}</button>`).join('')}</td></tr>`; }).join('')}</table>`}
      <input type="text" placeholder="comment" value="${(val(rows[0],'comment')||'').replace(/"/g,'&quot;')}">`;
    el.querySelectorAll('input[type=radio]').forEach(i => i.onchange = () => { rows.forEach(r => set(r, 'usable', i.value)); save(); });
    el.querySelectorAll('input[type=number]').forEach(i => i.onchange = () => { const r = rows.find(r => r.item_index == i.dataset.i); set(r, 'label_fraction_left', i.value); if (!val(r,'usable')) rows.forEach(x => set(x,'usable','yes')); save(); });
    el.querySelectorAll('button[data-q]').forEach(b => b.onclick = () => { const r = rows.find(r => r.item_index == b.dataset.i); set(r, 'label_fraction_left', b.dataset.q); save(); });
    el.querySelector('input[type=text]').onchange = (e) => { set(rows[0], 'comment', e.target.value); save(); };
    el.querySelectorAll('img').forEach(img => img.onclick = () => { const z = document.getElementById('zoom'); z.querySelector('img').src = img.src; z.style.display = 'flex'; });
    list.appendChild(el);
  }
  document.getElementById('count').textContent = `${checked}/${Object.keys(pairs).length} pairs checked`;
}
document.getElementById('zoom').onclick = (e) => e.currentTarget.style.display = 'none';
document.getElementById('filter').onchange = render;
document.getElementById('reset').onclick = () => { if (confirm('Drop all local edits?')) { edits = {}; save(); } };
document.getElementById('dl').onclick = () => {
  const esc = (s) => { s = String(s ?? ''); return /[",\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  const lines = [FIELDS.join(',')].concat(ROWS.map(r => FIELDS.map(f => esc(val(r, f))).join(',')));
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([lines.join('\\n') + '\\n'], {type: 'text/csv'}));
  a.download = 'labels.csv'; a.click();
};
render();
</script></body></html>
"""


def main() -> None:
    rows = [r for pair in read_labels().values() for r in pair]
    html = PAGE.replace("__FIELDS__", json.dumps(FIELDS)).replace("__ROWS__", json.dumps(rows, ensure_ascii=False))
    path = OUT / "review.html"
    path.write_text(html, encoding="utf-8")
    print(f"wrote {os.path.relpath(path)} ({len({r['pair_id'] for r in rows})} pairs). "
          f"Download labels.csv from the page and replace {os.path.relpath(LABELS)}.")


if __name__ == "__main__":
    main()
