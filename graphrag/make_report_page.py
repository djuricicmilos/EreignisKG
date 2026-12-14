import json

SRC = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\reports.json"
OUT = r"C:\Users\Marija\OneDrive - Republički zavod za statistiku\Desktop\Master\Semantički veb\Projekat 2\EreignisKG_outputs\outputs\reports.html"

with open(SRC, encoding="utf-8") as f:
    data = json.load(f)

items = []
for cuid, r in data.items():
    r = dict(r)
    r["id"] = cuid
    items.append(r)

HTML = r"""<!DOCTYPE html>
<html lang="sr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EreignisKG — Sažeci zajednica</title>
<style>
:root{--bg:#f4f5f7;--surface:#fff;--surface2:#eceef2;--border:#d8dbe3;--text:#16181d;--muted:#5d6270;--accent:#3d4a9e;--accent-soft:#e6e8f6;--ok:#1f6f4a;--ok-soft:#e2f0e8;--warn:#8a5b00;--warn-soft:#f7ecd9;}
@media(prefers-color-scheme:dark){:root{--bg:#14161b;--surface:#1c1f26;--surface2:#23262f;--border:#343845;--text:#e8eaef;--muted:#a0a6b6;--accent:#9aa6ee;--accent-soft:#262b45;--ok:#74c89c;--ok-soft:#1b2f26;--warn:#d9a95c;--warn-soft:#30271a;}}
*{box-sizing:border-box}
body{margin:0;padding:0 16px 64px;background:var(--bg);color:var(--text);font:400 16px/1.6 "IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:60rem;margin:0 auto}
header{padding:48px 0 24px;border-bottom:2px solid var(--text)}
.eyebrow{font:500 12px/1 ui-monospace,monospace;letter-spacing:.1em;text-transform:uppercase;color:var(--accent);margin:0 0 12px}
h1{font:600 clamp(28px,5vw,40px)/1.15 Georgia,serif;margin:0 0 10px;letter-spacing:-.01em}
.lede{color:var(--muted);margin:0 0 20px;max-width:46rem}
.stats{display:flex;flex-wrap:wrap;gap:12px}
.stat{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:12px 16px;min-width:110px}
.stat b{display:block;font:600 1.6rem/1 Georgia,serif;color:var(--accent)}
.stat span{font:500 11px/1.4 ui-monospace,monospace;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
.method{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:18px 20px;margin:20px 0}
.method summary{font:600 1.1rem/1.3 Georgia,serif;cursor:pointer;list-style:none}
.method summary::-webkit-details-marker{display:none}
.method summary::before{content:"\25b8 ";color:var(--accent)}
.method[open] summary::before{content:"\25be "}
.method h3{font:600 1rem/1.35 Georgia,serif;margin:16px 0 6px}
.method p{color:var(--muted);margin:6px 0 10px;max-width:54rem}
.method code{font-family:ui-monospace,monospace;font-size:.85em;background:var(--surface2);padding:.08em .3em;border-radius:4px;color:var(--text)}
.method .scroll{overflow-x:auto;margin:6px 0 2px}
.method table{border-collapse:collapse;width:100%;font-size:.9rem;min-width:36rem}
.method th,.method td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top}
.method thead th{font:500 11px/1.3 ui-monospace,monospace;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);white-space:nowrap}
.method td.p{font-family:ui-monospace,monospace;font-size:.82rem;white-space:nowrap;color:var(--accent)}
.method tr.no td.p{color:var(--muted)}
.controls{position:sticky;top:0;background:var(--bg);padding:18px 0;display:flex;flex-wrap:wrap;gap:10px;align-items:center;border-bottom:1px solid var(--border);z-index:5}
input,select{font:inherit;padding:9px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text)}
input{flex:1;min-width:200px}
#count{font:500 13px/1 ui-monospace,monospace;color:var(--muted)}
.card{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:18px 20px;margin:16px 0}
.card h2{font:600 1.2rem/1.3 Georgia,serif;margin:0 0 10px}
.badges{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 12px}
.badge{font:500 11px/1 ui-monospace,monospace;letter-spacing:.04em;padding:5px 9px;border-radius:5px;background:var(--surface2);color:var(--muted);border:1px solid var(--border)}
.badge.lvl{background:var(--accent-soft);color:var(--accent)}
.badge.rate{background:var(--ok-soft);color:var(--ok)}
.badge.rate.mid{background:var(--warn-soft);color:var(--warn)}
.summary{margin:0 0 10px;max-width:52rem}
details.card-d{margin-top:8px}
summary.more{cursor:pointer;font:500 14px/1 inherit;color:var(--accent);padding:4px 0}
.finding{margin:10px 0;padding-left:14px;border-left:2px solid var(--border)}
.finding b{display:block;margin-bottom:3px}
.finding p{margin:0;color:var(--muted);font-size:.94rem}
footer{margin-top:48px;padding-top:18px;border-top:1px solid var(--border);color:var(--muted);font-size:.85rem}
</style>
</head>
<body>
<div class="wrap">
<header>
  <p class="eyebrow">EreignisKG · GraphRAG · Step 2</p>
  <h1>Sažeci zajednica pojmova</h1>
  <p class="lede">Tematske grupe pojmova iz korpusa, svaka sa automatski generisanim sažetkom (naslov, sažetak, ocena koherentnosti, ključni nalazi). Dobijeno projekcijom RDF grafa, Leiden grupisanjem i LLM sumiranjem.</p>
  <div class="stats" id="stats"></div>
</header>
<details class="method">
<summary>Metodologija — izbor predikata za projekciju</summary>
<p>Čvorovi su <code>ek:Concept</code> i <code>ek:Term</code>. Veze se grade samo iz terminološkog sloja; paginacija i hiperlinkovi su <b>namerno izostavljeni</b> da zajednice ne bi bile „sadržaj knjige".</p>
<h3>Veze koje ulaze u projekciju</h3>
<div class="scroll"><table>
<thead><tr><th>Predikat</th><th>Tip veze</th><th>Težina</th><th>Broj</th><th>Zašto</th></tr></thead>
<tbody>
<tr><td class="p">ek:discussesConcept</td><td>Concept — Concept (ko-okurencija)</td><td>broj zajedničkih strana</td><td>54.177</td><td>Dva pojma se povezuju kad se razmatraju na istim stranama — glavni izvor težina.</td></tr>
<tr><td class="p">ek:expresses</td><td>Concept ↔ Term (most)</td><td>1.0</td><td>35.243</td><td>Povezuje pojam sa izrazom kojim se iskazuje.</td></tr>
<tr><td class="p">ek:renderedAs</td><td>Term — Term</td><td>1.0</td><td>22.768</td><td>Isto prevodno rešenje (izvorni i ciljni izraz).</td></tr>
<tr><td class="p">ek:distinguishedFrom</td><td>Term — Term</td><td>1.0</td><td>1.521</td><td>Eksplicitna filozofska razlika — najvredniji tip veze.</td></tr>
<tr><td class="p">ek:derivedFrom</td><td>Term — Term</td><td>1.0</td><td>532</td><td>Izvođenje jednog izraza iz drugog.</td></tr>
<tr><td class="p">ek:variantOf</td><td>Term — Term</td><td>0.2</td><td>125</td><td>Samo oblik reči; ontologija kaže da ne implicira isti pojam.</td></tr>
</tbody></table></div>
<h3>Veze namerno izostavljene</h3>
<div class="scroll"><table>
<thead><tr><th>Predikat</th><th>Zašto izbačeno</th></tr></thead>
<tbody>
<tr class="no"><td class="p">ek:mentionsTerm</td><td>Testirano (30.143 veze) → dobitak pokrivenosti samo +1%, verovatno šum. Vraćeno.</td></tr>
<tr class="no"><td class="p">ek:nextPage, ek:previousPage</td><td>Paginacija — lančane veze kroz knjigu; dominirale bi i zajednice bi bile „sadržaj knjige".</td></tr>
<tr class="no"><td class="p">ek:linksTo</td><td>Hiperlink nije sadržinska veza među pojmovima.</td></tr>
<tr class="no"><td class="p">ek:citesPage</td><td>Citat strane, ne odnos pojmova.</td></tr>
<tr class="no"><td class="p">ek:pageOf, ek:contains</td><td>Pripadnost publikaciji — već u ontologiji.</td></tr>
<tr class="no"><td class="p">ek:hasAuthor, ek:translatedBy</td><td>Bibliografski sloj — zaslužuje svoju projekciju.</td></tr>
</tbody></table></div>
<p>Prati sekciju 03 „Procene GraphRAG plana", uz dopunu <code>ek:expresses</code> kao most Concept↔Term.</p>
</details>
<div class="controls">
  <input id="q" placeholder="Pretraga po naslovu ili sažetku…">
  <select id="lvl"><option value="">Svi nivoi</option><option value="coarse">Širok (coarse)</option><option value="fine">Uzak (fine)</option></select>
  <select id="sort"><option value="rating">Ocena ↓</option><option value="size">Veličina ↓</option><option value="title">Naziv A–Š</option></select>
  <span id="count"></span>
</div>
<div id="list"></div>
<footer>EreignisKG — GraphRAG sloj. Sažeci su utemeljeni na pojmovima i strukturi grafa; citati iz korpusa (evidenceText) se mogu dodati naknadno.</footer>
</div>
<script>
const DATA = __DATA__;
const lvlName = {coarse:"širok", fine:"uzak"};
function esc(s){return String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function stats(){
  const n=DATA.length, c=DATA.filter(d=>d.level==="coarse").length, f=n-c;
  const avg=(DATA.reduce((s,d)=>s+(+d.rating||0),0)/n).toFixed(1);
  document.getElementById("stats").innerHTML=
    `<div class="stat"><b>${n}</b><span>sažetaka</span></div>`+
    `<div class="stat"><b>${c}</b><span>širokih tema</span></div>`+
    `<div class="stat"><b>${f}</b><span>uskih tema</span></div>`+
    `<div class="stat"><b>${avg}</b><span>prosečna ocena</span></div>`;
}
function render(){
  const q=document.getElementById("q").value.toLowerCase();
  const lvl=document.getElementById("lvl").value;
  const sort=document.getElementById("sort").value;
  let rows=DATA.filter(d=>(!lvl||d.level===lvl) &&
    (!q || (d.title+" "+d.summary).toLowerCase().includes(q)));
  rows.sort((a,b)=> sort==="title" ? a.title.localeCompare(b.title,"sr")
    : sort==="size" ? (b.size-a.size) : (b.rating-a.rating));
  document.getElementById("count").textContent=rows.length+" prikazano";
  document.getElementById("list").innerHTML = rows.map(d=>{
    const rc = d.rating>=8 ? "rate" : "rate mid";
    const finds=(d.findings||[]).map(f=>
      `<div class="finding"><b>${esc(f.summary)}</b><p>${esc(f.explanation)}</p></div>`).join("");
    return `<div class="card">
      <h2>${esc(d.title)}</h2>
      <div class="badges">
        <span class="badge lvl">${lvlName[d.level]||d.level}</span>
        <span class="badge">${d.size} čvorova · ${d.n_concepts} pojmova</span>
        <span class="badge ${rc}">ocena ${d.rating}</span>
      </div>
      <p class="summary">${esc(d.summary)}</p>
      <details class="card-d"><summary class="more">Ključni nalazi (${(d.findings||[]).length})</summary>${finds}</details>
    </div>`;
  }).join("");
}
stats();
["q","lvl","sort"].forEach(id=>document.getElementById(id).addEventListener("input",render));
render();
</script>
</body>
</html>"""

html = HTML.replace("__DATA__", json.dumps(items, ensure_ascii=False))
with open(OUT, "w", encoding="utf-8") as f:
    f.write(html)
print(f"Snimljeno -> {OUT}  ({len(items)} sažetaka)")