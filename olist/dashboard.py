"""Offline dashboard. All source text is escaped before insertion into HTML."""
from html import escape

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f2f5f7;color:#183040;font:15px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main,header>div{max-width:1300px;margin:auto;padding:0 4%}
header{background:#102938;color:white;padding:22px 0 0}
.flex,nav{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.spread{justify-content:space-between}
.logo{width:32px;height:32px;display:flex;align-items:end;gap:3px;padding:5px;border-radius:8px;background:#89edcb}
.logo i{width:6px;height:100%;background:#133843;border-radius:2px}
.logo i:first-child{height:52%}.logo i:last-child{height:72%}
strong{font-size:17px;letter-spacing:-.4px}
small,.muted{font-size:13px;color:#536877}
header small{color:#bcceD8}
.pill{display:inline-block;border-radius:6px;padding:3px 9px;font-size:12px;font-weight:650;letter-spacing:.2px;background:#d9f5ee;color:#086356}
.warn{background:#fff0cf;color:#884309}
.dim{background:#e9eff4;color:#41586a}
nav{margin-top:21px;gap:8px 26px}
button,input,select{font:inherit;border:1px solid #cfdae2;background:white;color:inherit;border-radius:7px;padding:8px 12px;max-width:100%}
button,select{cursor:pointer}
button:hover{background:#edf5f5}
nav button{font-size:14px;border:0;background:none;color:#c8d8e2;border-radius:0;border-bottom:3px solid transparent;padding:6px 0 12px}
nav button.active,nav button:hover{border-color:#78e1c1;background:none;color:white}
h1,h2,p{margin:0}
h1{letter-spacing:-1.3px;font-size:clamp(25px,3vw,34px);line-height:1.2}
h2{font-size:18px;letter-spacing:-.4px}
section{padding:30px 0}
.grid{display:grid;gap:16px;margin:18px 0;grid-template-columns:repeat(2,minmax(0,1fr))}
.kpis{grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr))}
article{min-width:0;background:white;border:1px solid #dbe4e8;border-radius:14px;padding:20px;box-shadow:0 2px 3px #132f3c05}
article+article.stack{margin-top:16px}
article p{margin-top:5px;font-size:13px;color:#536877}
.num{font-weight:640;font-size:clamp(24px,2.2vw,33px);letter-spacing:-1px;overflow-wrap:anywhere}
.label{font-weight:600;color:#456174;font-size:14px}
.table{overflow:auto;max-height:62vh;margin-top:15px}
table{width:100%;border-collapse:collapse;font-size:14px;text-align:left}
td,th{border-bottom:1px solid #e5edf1;padding:11px;vertical-align:top;overflow-wrap:anywhere;min-width:96px}
th{position:sticky;top:0;background:#f3f6f8;color:#435a69;font-size:13px;font-weight:600}
td.r,th.r{text-align:right;white-space:nowrap}
tr:hover{background:#f4faf9}
code{font-size:12px;overflow-wrap:anywhere}
.bars{margin-top:18px;max-height:390px;overflow:auto;padding-right:6px}
.bar{display:grid;grid-template-columns:minmax(66px,32%) 1fr auto;gap:12px;align-items:center;font-size:13px;margin-bottom:12px;overflow-wrap:anywhere}
.track{height:11px;border-radius:3px;background:#edf2f5}
.track i{display:block;height:100%;background:#078979;border-radius:3px}
article:nth-child(even) .track i{background:#4376b6}
.toolbar{margin:20px 0}
footer{padding:0 0 24px}
@media(max-width:760px){.grid{grid-template-columns:1fr}article{padding:15px}nav{gap:15px}.bar{gap:6px;font-size:12px}}
@media print{section[hidden]{display:block}nav,.toolbar{display:none}.table,.bars{overflow:visible;max-height:none}article{break-inside:avoid}*{print-color-adjust:exact}}
"""

SCRIPT = """
const tabs = document.querySelectorAll('nav button');
function show(){
  const id = [...tabs].find(t => t.dataset.id === location.hash.slice(1))?.dataset.id || 'overview';
  for(const t of tabs){
    const selected = t.dataset.id === id;
    t.classList.toggle('active',selected);
    t.setAttribute('aria-pressed',selected);
    document.getElementById(t.dataset.id).hidden = !selected;
  }
}
for(const t of tabs) t.onclick=()=>{location.hash=t.dataset.id; show()};
window.addEventListener('hashchange',show);
show();
for(const section of document.querySelectorAll('section')){
  const search = section.querySelector('input'), filter = section.querySelector('select');
  if(!search) continue;
  const rows = section.querySelectorAll('tbody tr');
  function apply(){
    let n=0;
    for(const row of rows){
      row.hidden = (filter.value && row.dataset.filter !== filter.value) ||
        !row.textContent.toLowerCase().includes(search.value.trim().toLowerCase());
      if(!row.hidden) n++;
    }
    section.querySelector('output').textContent = n + ' of ' + rows.length + ' shown';
  }
  search.oninput=filter.onchange=apply;
  apply();
}
for(const b of document.querySelectorAll('.toggle')) b.onclick=()=>{
  const chart = b.closest('article');
  const graph = chart.querySelector('.graph'), table = chart.querySelector('.table');
  table.hidden = !table.hidden;
  graph.hidden = !table.hidden;
  b.textContent = graph.hidden ? 'Chart' : 'Table';
};
"""


def h(value):
    return escape(str(value)) if value is not None else '—'


def fmt(n, unit='count'):
    if n is None:
        return '—'
    if unit == 'BRL':
        return f'R$ {n:,.2f}'
    if unit == '%':
        return f'{n:,.2f}%'
    if unit == 'days':
        return f'{n:,.2f} days'
    if unit == 'score':
        return f'{n:,.2f} / 5'
    return f'{n:,}'


def table(head, rows, hidden=False):
    headers = ''.join(f'<th class="{"r" if x.startswith("#") else ""}">{h(x.lstrip("#"))}</th>' for x in head)
    body = []
    for key, cells in rows:
        markup = ''.join(f'<td class="{"r" if col.startswith("#") else ""}">{cell}</td>'
                         for col, cell in zip(head, cells))
        body.append(f'<tr data-filter="{h(key)}">{markup}</tr>')
    return (f'<div class="table" {"hidden" if hidden else ""}><table><thead><tr>{headers}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def toolbar(label, values):
    options = ''.join(f'<option>{h(x)}</option>' for x in sorted(set(values)))
    return (f'<div class="toolbar flex"><input aria-label="Search {label}" placeholder="Search {label}…">'
            f'<select aria-label="Filter {label}"><option value="">All {label}</option>{options}</select>'
            '<output class="muted" aria-live="polite"></output></div>')


def chart(item):
    rows, unit = item['rows'], item['unit']
    peak = max([r['value'] or 0 for r in rows] + [0]) or 1
    bars, data = [], []
    for r in rows:
        name, value = h(r['label']), fmt(r['value'], unit)
        width = max(0, r['value'] or 0) / peak * 100
        bars.append(f'<div class="bar"><span>{name}</span><span class="track"><i style="width:{width:.5f}%"></i></span><b>{value}</b></div>')
        data.append(('', (name, value)))
    graph = '<div class="graph bars">' + ''.join(bars) + '</div>'
    if item.get('kind') == 'trend' and rows:
        bars = []
        for r in rows:
            name, value = h(r['label']), fmt(r['value'], unit)
            height = max(0, r['value'] or 0) / peak * 100
            bars.append(f'<div tabindex="0" class="month" title="{name} · {value}"><b>{value}</b>'
                        f'<i style="height:{height:.5f}%"></i><span>{name}</span></div>')
        graph = '<div class="graph trend">' + ''.join(bars) + '</div>'
    if not rows:
        graph = '<p class="graph">No observations.</p>'
    return (f'<article><div class="flex spread"><h2>{h(item["title"])}</h2>'
            '<button class="toggle muted">Table</button></div>'
            f'<p>{h(item["note"])}</p>{graph}{table(["Group","#Value"],data,True)}</article>')


STYLE += """
.toggle{padding:4px 9px}
.trend{display:flex;height:260px;padding:45px 4px 31px;gap:7px;overflow:auto}
.month{flex:1 0 12px;position:relative;display:flex;align-items:flex-end;justify-content:center;background:#f4f8fa;border-radius:4px}
.month i{background:#087f74;width:100%;border-radius:4px}
.month span{font-size:12px;position:absolute;bottom:-24px}
.month:not(:nth-child(4n+2)) span{display:none}.month b{display:none;position:absolute;top:-32px;font-size:12px;background:#183040;color:white;padding:3px 7px;white-space:nowrap;border-radius:4px}
.month:nth-child(-n+4) b{left:0}.month:nth-last-child(-n+4) b{right:0}
.month:is(:hover,:focus) i{background:#426fb7}
.month:is(:hover,:focus) b{display:block;z-index:2}
[hidden]{display:none!important}
"""


def render(report: dict) -> str:
    m, files, profiles = report['metrics'], report['files'], report['profiles']
    names = ['customers', 'orders', 'items', 'products', 'payments', 'reviews',
             'sellers', 'translations', 'geolocation']
    missing = [x for x in names if x not in m['tables']]
    coverage = f'{len(m["tables"])} of 9 datasets loaded · {sum(m["tables"].values()):,} rows'
    if missing:
        coverage += ' · Missing ' + ', '.join(missing)
    demo = '<span class="pill warn">Synthetic demo</span>' if report['demo'] else ''
    nav = ''.join(f'<button data-id="{key}">{name}</button>' for key, name in (
        ('overview', 'Overview'), ('checks', 'Quality'), ('profile', 'Columns'), ('audit', 'Files')))
    cards = ''.join(f'<article><div class="label">{h(k["label"])}</div>'
                    f'<div class="num">{fmt(k["value"],k["unit"])}</div><p>{h(k["note"])}</p></article>'
                    for k in m['kpis'])
    if not cards:
        cards = '<article>No summary measures available. Check the Columns and Files tabs.</article>'
    charts = ''.join(chart(c) for c in sorted(m['charts'],key=lambda x: 0 if x.get('kind')=='trend' else 1 if x['title'].startswith('Low ratings') else 2))
    checks = []
    for c in m['checks']:
        status = 'Flagged' if c['issues'] else ('Clear' if c['total'] else 'No rows')
        checks.append((status, (h(c['label']), fmt(c['issues']), fmt(c['total']), h(c['note']))))
    check_table = (toolbar('results', (s for s,_ in checks)) +
                   table(['Rule','#Issues','#Checked','Interpretation'], checks)) if checks else '<p>No checks available.</p>'
    profile = toolbar('tables',m['tables']) + table(
        ['Table','Column','#Rows','#Missing','#Missing %','#Distinct'], (
            (p['table'], (h(p['table']), h(p['column']), fmt(p['rows']), fmt(p['missing']),
                          fmt(p['missing'] * 100 / p['rows'] if p['rows'] else None, '%'), fmt(p['distinct'])))
            for p in profiles))
    inputs = []
    for f in files:
        s = f['status']
        color = {'loaded':'', 'duplicate':'dim'}.get(s,'warn')
        inputs.append((s, (h(f['file']), h(f['table'] or None), f'<span class="pill {color}">{h(s)}</span>',
                           fmt(f['rows']), h(f['reason'] or None), f'<code>{h(f["sha256"] or None)}</code>')))
    audit = toolbar('statuses',(s for s,_ in inputs)) + table(
        ['Source file','Dataset','Status','#Rows','Details','SHA-256'], inputs)
    rejected = sum(s == 'quarantined' for s,_ in inputs)
    warning = f'<span class="pill warn">{rejected} quarantined</span>' if rejected else ''
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Olist · Commerce analytics</title><style>{STYLE}</style></head>
<body><header><div><div class="flex spread"><div class="flex"><div class="logo"><i></i><i></i><i></i></div>
<strong>Olist &nbsp; / &nbsp; Commerce analytics</strong>{demo}{warning}</div>
<small>Snapshot &nbsp; {h(report['generated'])}</small></div><nav>{nav}</nav></div></header>
<main><section id="overview"><h1>Business overview</h1><p class="muted">{coverage}</p>
<div class="grid kpis">{cards}</div><div class="grid">{charts}</div></section>
<section id="checks"><h1>Data quality</h1><p class="muted">Each check uses its own population. A record may trigger multiple checks.</p>
<article style="margin-top:20px">{check_table}</article></section>
<section id="profile"><h1>Column profiles</h1><p class="muted">Completeness and distinct values across loaded tables.</p>
<article style="margin-top:20px">{profile}</article></section>
<section id="audit"><h1>Ingestion audit</h1><p class="muted">Only loaded files contribute to the metrics.</p>
<article style="margin-top:20px">{audit}</article></section>
<footer class="muted">Olist · Offline snapshot · Monetary values in Brazilian reais</footer>
</main><script>{SCRIPT}</script></body></html>"""
