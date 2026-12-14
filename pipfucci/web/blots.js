'use strict';
// Western blots page (a tool, no Incucyte experiment needed). Blot experiments, each with an Overview
// (lanes, proteins, replicates, checklist), one tab per replicate (a chemiluminescence and a colorimetric
// image per protein; box the bands, adjust lanes, mark the ladder's kDa) and a Final figure tab (averages
// and a publication figure: blot strips with lane names and kDa marks, and bar graphs). Measuring and
// storage: blots.py; everything saves itself in ~/Documents/Mitosight western blots/<experiment>/.

const WB_COLORS = ['#7AB0FF', '#C59BFF', '#5FD4C4', '#F27FB2', '#B8C46A', '#7FD1F7'];
const WB_LC = '#F59E5B';
const WB_MARK = '#F4C152';
const WB_BG = { baseline: 'Lane baseline (like ImageJ)', edges: 'Box edges', none: 'None (already corrected)' };
const WB_X = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#E5486E" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"></path></svg>';

function wbState() {
  return S.wb || (S.wb = { list: null, an: null, tab: 'overview', pid: null, view: 'chemi', mode: null, drag: null, crops: {}, figVer: 0, figSvg: null });
}
function wbExp() { return S.wb.an.exp; }
function wbColor(e, pid) {
  const p = e.proteins.find((x) => x.id === pid);
  if (!p) return '#999';
  if (p.role === 'loading') return WB_LC;
  return WB_COLORS[e.proteins.filter((x) => x.role === 'target').findIndex((x) => x.id === pid) % WB_COLORS.length];
}
function wbEnt(r, pid) { return ((wbExp().data[String(r)] || {})[pid]) || null; }
function wbHead(title, right = '', back = false) {
  return `<div class="head"><div class="title"><span class="eyebrow">${back ? '<button type="button" class="linkbtn" id="wb-back">‹ All blot experiments</button>' : 'Tool · no Incucyte experiment needed'}</span><h1>${title}</h1></div>${right}</div>`;
}

function wbConfirm(msg, yes = 'Remove') {
  return new Promise((res) => {
    const d = document.createElement('div');
    d.className = 'wb-confirm';
    d.innerHTML = `<div class="wb-confirm-box" role="alertdialog" aria-modal="true" aria-label="Please confirm"><p>${esc(msg)}</p><div style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" data-n>Cancel</button><button class="btn primary" data-y>${esc(yes)}</button></div></div>`;
    document.body.appendChild(d);
    const done = (v) => { d.remove(); res(v); };
    d.querySelector('[data-y]').onclick = () => done(true);
    d.querySelector('[data-n]').onclick = () => done(false);
    d.onclick = (ev) => { if (ev.target === d) done(false); };
    d.onkeydown = (ev) => { if (ev.key === 'Escape') done(false); };
    d.querySelector('[data-n]').focus();
  });
}

const WB_FILE_HELP = `<div class="info" style="align-items:flex-start">${ICON.info}<div><strong>The best files:</strong> for each protein, the chemiluminescence image as the original 16-bit TIFF from the imager, exported without contrast or brightness changes (Bio-Rad Image Lab: File › Export › Export for Analysis; LI-COR, iBright and others: the 16-bit TIFF), from the longest exposure in which no band is saturated; and the colorimetric (white-light) image of the same membrane, which shows the prestained ladder for the molecular weights. Avoid JPEGs, screenshots and pictures pasted into PowerPoint.</div></div>`;

// ---------------------------------------------------------------- saving
async function wbSave(mutate) {
  const W = S.wb;
  if (mutate) mutate(wbExp());
  try {
    W.an = await api('blot_save', { exp: wbExp() });
    renderBlots();
  } catch (err) { fail(err); }
}

async function wbLoad(name) {
  const W = wbState();
  try {
    W.an = await api('blot_load', { name });
    W.tab = 'overview'; W.mode = null; W.crops = {};
    renderBlots();
  } catch (err) { fail(err); }
}

// ---------------------------------------------------------------- page
async function renderBlots() {
  const W = wbState();
  if (!W.an) return wbRenderList();
  const e = wbExp(), an = W.an, ck = an.checklist;
  const missingIn = (r) => ck.missing.filter((m) => m.rep === r && !m.text.startsWith('Final')).length;
  const tabs = [['overview', 'Overview & checklist']].concat(e.replicates.map((n, r) => [r, n])).concat([['final', 'Final figure']]);
  const tabBar = `<div class="wb-tabs" role="tablist" aria-label="Parts of the experiment">${tabs.map(([k, label]) => {
    const miss = typeof k === 'number' ? missingIn(k) : k === 'overview' ? ck.total - ck.done : 0;
    return `<button type="button" role="tab" data-tab="${k}" aria-selected="${W.tab === k}">${esc(label)}${miss ? ` <span class="wb-badge" title="${miss} missing">${miss}</span>` : typeof k === 'number' ? ` <span class="wb-ok" title="Complete">${ICON.check}</span>` : ''}</button>`;
  }).join('')}</div>`;
  const right = `<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="wb-rename">Rename</button><button class="btn" id="wb-reveal">${ICON.folder} Show in Finder</button><button class="btn" id="wb-csv">${ICON.down} Save as CSV</button></div>`;
  let body = '';
  if (W.tab === 'overview') body = wbOverviewHTML();
  else if (W.tab === 'final') body = wbFinalHTML();
  else body = wbReplicateHTML(Math.min(W.tab, e.replicates.length - 1));
  main.innerHTML = wbHead(esc(e.name), right, true) + tabBar + body;
  $('#wb-back').onclick = () => { W.an = null; W.list = null; renderBlots(); };
  $('#wb-reveal').onclick = () => api('reveal', { path: an.folder }).catch(fail);
  $('#wb-csv').onclick = async () => {
    try { const r = await api('blot_export', { name: e.name }); toast('Saved the band intensities (each replicate and the averages) as CSV.', { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 }); } catch (err) { fail(err); }
  };
  $('#wb-rename').onclick = () => wbRename();
  $$('[data-tab]').forEach((b) => b.onclick = () => {
    const k = b.dataset.tab;
    W.tab = k === 'overview' || k === 'final' ? k : +k;
    W.mode = null; W.drag = null;
    renderBlots();
  });
  if (W.tab === 'overview') wbBindOverview();
  else if (W.tab === 'final') wbBindFinal();
  else wbBindReplicate(Math.min(W.tab, e.replicates.length - 1));
}

async function wbRenderList() {
  const W = S.wb;
  if (!W.list) {
    main.innerHTML = wbHead('Western blots') + '<p class="muted">Loading…</p>';
    try { W.list = await api('blot_list', {}); } catch (err) { return fail(err); }
  }
  const L = W.list;
  const cards = L.experiments.map((x) => `<button type="button" class="wb-exp" data-open="${esc(x.name)}">
      <span class="wb-exp-name">${esc(x.name)}</span>
      <span class="small muted">${x.proteins.map(esc).join(' · ') || 'No proteins yet'} · ${x.replicates} replicates · ${x.lanes} lanes</span>
      <span class="wb-bar" aria-hidden="true"><span style="width:${x.total ? Math.round((100 * x.done) / x.total) : 0}%"></span></span>
      <span class="small muted">${x.done} of ${x.total} done · ${esc(x.updated)}</span></button>`).join('');
  main.innerHTML = wbHead('Western blots', `<button class="btn" id="wb-root">${ICON.folder} Show folder</button>`) +
    `<p class="muted" style="max-width:900px;margin:-6px 0 16px">Blot experiments with replicates: band intensities normalised to a loading control, averaged across replicates, and a publication-ready figure with the blots, lane names and molecular weights.</p>
    <section class="card"><div class="card-head"><div><h2>New experiment</h2><p>Each experiment has a tab for each replicate and one for the final figure. Lanes, proteins and replicates can be changed at any time.</p></div></div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><input class="input" id="wb-title" placeholder="Name, e.g. p21 after palbociclib (HeLa)" style="flex:1 1 320px;max-width:520px" aria-label="Name of the new experiment">
      <button class="btn primary" id="wb-create">${ICON.plus} Create</button><button class="btn" id="wb-example">Try an example experiment</button></div>
      ${WB_FILE_HELP}</section>
    ${L.experiments.length ? `<section class="card"><h2>Your blot experiments</h2><div class="wb-exps">${cards}</div></section>` : ''}`;
  $('#wb-root').onclick = () => api('reveal', { path: L.root }).catch(fail);
  const create = async () => {
    try {
      W.an = await api('blot_new', { title: $('#wb-title').value.trim() });
      W.tab = 'overview'; W.crops = {};
      renderBlots();
    } catch (err) { fail(err); }
  };
  $('#wb-create').onclick = create;
  $('#wb-title').onkeydown = (ev) => { if (ev.key === 'Enter') create(); };
  $('#wb-example').onclick = async () => {
    try { W.an = await api('blot_example', {}); W.tab = 'overview'; W.crops = {}; renderBlots(); } catch (err) { fail(err); }
  };
  $$('[data-open]').forEach((b) => b.onclick = () => wbLoad(b.dataset.open));
}

function wbRename() {
  const e = wbExp();
  if ($('.wb-rename-box')) return;
  const box = document.createElement('div');
  box.className = 'wb-rename-box';
  box.innerHTML = `<label class="small" for="wb-newname">New name</label><input class="input" id="wb-newname" value="${esc(e.name)}" style="flex:1 1 280px;max-width:480px"><button class="btn primary sm" id="wb-rn-ok">Rename</button><button class="btn sm" id="wb-rn-no">Cancel</button>`;
  $('.head').after(box);
  $('#wb-newname').focus();
  const ok = async () => {
    try { S.wb.an = await api('blot_rename', { name: e.name, title: $('#wb-newname').value.trim() }); renderBlots(); } catch (err) { fail(err); }
  };
  $('#wb-rn-ok').onclick = ok;
  $('#wb-newname').onkeydown = (ev) => { if (ev.key === 'Enter') ok(); if (ev.key === 'Escape') box.remove(); };
  $('#wb-rn-no').onclick = () => box.remove();
}

// ---------------------------------------------------------------- Overview: setup and checklist
function wbOverviewHTML() {
  const e = wbExp(), ck = S.wb.an.checklist;
  const pct = ck.total ? Math.round((100 * ck.done) / ck.total) : 0;
  const yes = (v, what) => `<span class="wb-ck ${v ? 'ok' : 'no'}" title="${what}: ${v ? 'done' : 'missing'}">${v ? ICON.check : WB_X}<span>${what}</span></span>`;
  const grid = `<div class="tablewrap"><table class="tbl wb-cktbl"><thead><tr><th>Protein</th>${e.replicates.map((r) => `<th>${esc(r)}</th>`).join('')}<th>Final figure</th></tr></thead><tbody>
    ${e.proteins.map((p, j) => `<tr><td><span class="wb-sw" style="background:${wbColor(e, p.id)}"></span> <strong>${esc(p.name)}</strong>${p.role === 'loading' ? ' <span class="small muted">loading control</span>' : ''}</td>
      ${e.replicates.map((_, r) => { const c = ck.cells[r][j]; return `<td><button type="button" class="wb-cell" data-go="${r}:${p.id}" aria-label="Open ${esc(e.replicates[r])}, ${esc(p.name)}">${yes(c.chemi, 'Chemi')}${yes(c.color, 'Ladder')}${yes(c.box, 'Box')}</button></td>`; }).join('')}
      <td>${yes(ck.kda[p.id], 'kDa')}</td></tr>`).join('')}</tbody></table></div>`;
  const missing = ck.missing.length
    ? `<ul class="wb-missing">${ck.missing.map((m) => `<li>${m.rep != null ? `<button type="button" class="linkbtn" data-go="${m.rep}:${m.pid}">${esc(m.text)}</button>` : esc(m.text)}</li>`).join('')}</ul>`
    : `<div class="info">${ICON.check}<div>Nothing missing: every replicate has its images and boxes, and the final figure has its kDa marks.</div></div>`;
  return `<section class="card"><div class="card-head"><div><h2>Checklist</h2><p>${ck.done} of ${ck.total} done. Click a cell or a line to go there.</p></div></div>
      <div class="wb-bar big" aria-hidden="true"><span style="width:${pct}%"></span></div>${grid}${missing}</section>
    <div class="wb-cols">
      <section class="card"><h2>Lanes</h2>
        <div class="setrow"><div class="lbl"><label for="wb-n">Number of lanes</label><span>The same in every replicate.</span></div><input type="number" class="input" id="wb-n" min="1" max="40" value="${e.lanes}" style="flex:0 0 90px"></div>
        <div class="wb-names">${e.names.map((nm, i) => `<label class="wb-name"><span class="muted small mono">${i + 1}</span><input class="input" data-name="${i}" value="${esc(nm)}" aria-label="Name of lane ${i + 1}"></label>`).join('')}</div>
        <div class="setrow"><div class="lbl"><label for="wb-ref">Set to 1.0</label><span>The other lanes are shown relative to it (usually the control).</span></div><select class="input" id="wb-ref" style="flex:0 1 180px">${e.names.map((nm, i) => `<option value="${i}" ${e.reference === i ? 'selected' : ''}>${i + 1} · ${esc(nm)}</option>`).join('')}</select></div>
      </section>
      <section class="card"><h2>Proteins</h2><p class="small muted" style="margin:0">Each protein gets a place for its images in every replicate. One is the loading control (β-actin, GAPDH, tubulin, total protein…); the others are divided by it.</p>
        ${e.proteins.map((p) => `<div class="wb-line"><span class="wb-sw" style="background:${wbColor(e, p.id)}" aria-hidden="true"></span>
          <input class="input" data-pname="${p.id}" value="${esc(p.name)}" aria-label="Protein name">
          <select class="input" data-prole="${p.id}" aria-label="Role of ${esc(p.name)}"><option value="target" ${p.role === 'target' ? 'selected' : ''}>Protein</option><option value="loading" ${p.role === 'loading' ? 'selected' : ''}>Loading control</option></select>
          <button class="icon-btn" data-prm="${p.id}" aria-label="Remove ${esc(p.name)}" title="Remove">${ICON.x}</button></div>`).join('')}
        <div><button class="btn sm" id="wb-addp">${ICON.plus} Add a protein</button></div>
      </section>
      <section class="card"><h2>Replicates</h2>
        ${e.replicates.map((r, i) => `<div class="wb-line"><input class="input" data-rname="${i}" value="${esc(r)}" aria-label="Name of replicate ${i + 1}">${e.replicates.length > 1 ? `<button class="icon-btn" data-rrm="${i}" aria-label="Remove ${esc(r)}" title="Remove">${ICON.x}</button>` : ''}</div>`).join('')}
        ${e.replicates.length < 8 ? `<div><button class="btn sm" id="wb-addr">${ICON.plus} Add a replicate</button></div>` : ''}
        <h3 style="margin-top:10px">Measurement</h3>
        <div class="setrow"><div class="lbl"><label for="wb-bg">Background</label><span>Lane baseline: a line under each band between the empty membrane above and below it, as in ImageJ.</span></div><select class="input" id="wb-bg" style="flex:0 1 240px">${Object.entries(WB_BG).map(([k, t]) => `<option value="${k}" ${e.settings.background === k ? 'selected' : ''}>${t}</option>`).join('')}</select></div>
        <label class="small"><input type="checkbox" id="wb-center" ${e.settings.center ? 'checked' : ''}> Centre each lane on its band</label>
        <label class="small">Lane width <input type="range" id="wb-lw" min="0.4" max="1" step="0.05" value="${e.settings.lane_width}"> <span class="mono" id="wb-lw-v">${Math.round(e.settings.lane_width * 100)}%</span></label>
        <p class="small muted" style="margin:0">Each lane can also be made wider or narrower on its image (drag its edge).</p>
      </section></div>`;
}

function wbBindOverview() {
  const W = S.wb, e = wbExp();
  $$('[data-go]').forEach((b) => b.onclick = () => { const [r, pid] = b.dataset.go.split(':'); W.tab = +r; W.pid = pid; W.mode = null; renderBlots(); });
  $('#wb-n').onchange = (ev) => wbSave((x) => { x.lanes = clamp(parseInt(ev.target.value, 10) || 1, 1, 40); });
  $$('[data-name]').forEach((el) => el.onchange = () => wbSave((x) => { x.names[+el.dataset.name] = el.value.trim() || String(+el.dataset.name + 1); }));
  $('#wb-ref').onchange = (ev) => wbSave((x) => { x.reference = +ev.target.value; });
  $$('[data-pname]').forEach((el) => el.onchange = () => wbSave((x) => { x.proteins.find((p) => p.id === el.dataset.pname).name = el.value.trim() || 'Protein'; }));
  $$('[data-prole]').forEach((el) => el.onchange = () => wbSave((x) => { x.proteins.find((p) => p.id === el.dataset.prole).role = el.value; }));
  $$('[data-prm]').forEach((b) => b.onclick = async () => {
    const p = e.proteins.find((x) => x.id === b.dataset.prm);
    const has = e.replicates.some((_, r) => wbEnt(r, p.id));
    if (has && !(await wbConfirm(`Remove ${p.name} and its images from every replicate?`))) return;
    wbSave((x) => { x.proteins = x.proteins.filter((q) => q.id !== p.id); });
  });
  $('#wb-addp').onclick = () => wbAddProtein();
  $$('[data-rname]').forEach((el) => el.onchange = () => wbSave((x) => { x.replicates[+el.dataset.rname] = el.value.trim() || `Replicate ${+el.dataset.rname + 1}`; }));
  $$('[data-rrm]').forEach((b) => b.onclick = async () => {
    const i = +b.dataset.rrm;
    if (Object.keys(e.data[String(i)] || {}).length && !(await wbConfirm(`Remove ${e.replicates[i]} and its images?`))) return;
    wbSave((x) => {
      x.replicates.splice(i, 1);
      const d = {};
      Object.entries(x.data).forEach(([k, v]) => { const r = +k; if (r < i) d[k] = v; else if (r > i) d[String(r - 1)] = v; });
      x.data = d;
      Object.keys(x.figure.pick).forEach((pid) => { const r = x.figure.pick[pid]; if (r === i) delete x.figure.pick[pid]; else if (r > i) x.figure.pick[pid] = r - 1; });
    });
  });
  const ar = $('#wb-addr'); if (ar) ar.onclick = () => wbSave((x) => { x.replicates.push(`Replicate ${x.replicates.length + 1}`); });
  $('#wb-bg').onchange = (ev) => wbSave((x) => { x.settings.background = ev.target.value; });
  $('#wb-center').onchange = (ev) => wbSave((x) => { x.settings.center = ev.target.checked; });
  const lw = $('#wb-lw');
  lw.oninput = () => { $('#wb-lw-v').textContent = Math.round(lw.value * 100) + '%'; };
  lw.onchange = () => wbSave((x) => { x.settings.lane_width = +lw.value; });
}

function wbAddProtein() {
  const e = wbExp();
  const ids = new Set(e.proteins.map((p) => p.id));
  let i = 1; while (ids.has(`p${i}`)) i++;
  const k = e.proteins.filter((p) => p.role === 'target').length + 1;
  S.wb.pid = `p${i}`;
  wbSave((x) => {
    const lc = x.proteins.findIndex((p) => p.role === 'loading');
    const p = { id: `p${i}`, name: `Protein ${k}`, role: 'target' };
    if (lc >= 0) x.proteins.splice(lc, 0, p); else x.proteins.push(p);
  });
}

// ---------------------------------------------------------------- one replicate
function wbReplicateHTML(r) {
  const W = S.wb, e = wbExp(), an = W.an;
  if (!e.proteins.length) return `<section class="card"><p class="muted">Add a protein first.</p><div><button class="btn sm" id="wb-addp">${ICON.plus} Add a protein</button></div></section>`;
  if (!e.proteins.some((p) => p.id === W.pid)) W.pid = e.proteins[0].id;
  const pid = W.pid, p = e.proteins.find((x) => x.id === pid), ent = wbEnt(r, pid) || {};
  const ck = an.checklist.cells[r];
  const chips = `<div class="wb-chips" role="group" aria-label="Protein">${e.proteins.map((q, j) => {
    const c = ck[j], done = c.chemi && c.color && c.box;
    return `<button type="button" class="wb-chip" data-pid="${q.id}" aria-pressed="${q.id === pid}"><span class="wb-sw" style="background:${wbColor(e, q.id)}"></span>${esc(q.name)}${q.role === 'loading' ? ' <span class="muted small">(loading)</span>' : ''} ${done ? ICON.check : '<span class="wb-dot" title="Something missing"></span>'}</button>`;
  }).join('')}<button type="button" class="wb-chip" id="wb-addp">${ICON.plus} Add a protein</button></div>`;
  const slot = (kind, label, line) => {
    const f = ent[kind];
    return `<div class="wb-slot ${f ? 'has' : ''}"><div style="min-width:0"><strong>${label}</strong><div class="small muted" style="overflow-wrap:anywhere">${f ? esc(f.file) : line}</div></div>
      <div style="display:flex;gap:6px;flex:0 0 auto"><button class="btn sm ${f ? '' : 'primary'}" data-add="${kind}">${f ? 'Replace…' : 'Add image…'}</button>${f ? `<button class="icon-btn" data-del="${kind}" aria-label="Remove the ${label.toLowerCase()} image" title="Remove">${ICON.x}</button>` : ''}</div></div>`;
  };
  const m = an.replicates[r].rows[pid];
  let stage = '';
  if (ent.chemi && m) {
    const f = m.factor, pw = Math.ceil(m.image.width / f), ph = Math.ceil(m.image.height / f);
    const q = (kind, file) => `/api/blot_image?name=${encodeURIComponent(e.name)}&rep=${r}&pid=${pid}&kind=${kind}&rot=${ent.rotation}&inv=${ent.invert}&f=${encodeURIComponent(file)}`;
    if (!ent.color && W.view !== 'chemi') W.view = 'chemi';
    const view = W.view;
    const imgs = (view !== 'color' ? `<img class="wb-chemi" src="${q('chemi', ent.chemi.file)}" alt="Chemiluminescence image of ${esc(p.name)}" width="${pw}" height="${ph}" draggable="false">` : '')
      + (view !== 'chemi' && ent.color ? `<img class="wb-color" src="${q('color', ent.color.file)}" alt="Colorimetric image of ${esc(p.name)}" width="${pw}" height="${ph}" draggable="false">` : '');
    const ladder = an.ladders[e.figure.ladder] || [];
    const hint = W.mode === 'box' ? `Drag across the image to draw a box around the <strong>${esc(p.name)}</strong> bands: all ${e.lanes} lanes, with a little empty membrane above and below.`
      : W.mode === 'marks' ? `Click each ladder band near ${esc(p.name)}, from the top: the next value of the ladder is filled in (${ladder.slice(0, 5).join(', ')}… kDa); correct any value on the right.${ent.color ? '' : ' Add the colorimetric image to see the ladder.'}`
      : m.rect ? 'Drag the box to move it or its corners to resize it. Drag a lane’s edge (the small handles) to make that lane wider or narrower.' : 'Click “Box the bands”, then drag across the image.';
    const marks = ent.marks || [];
    stage = `<div class="wb-grid">
      <div class="wb-left">
        <div class="wb-tools">
          <div class="seg" role="group" aria-label="Image shown"><button type="button" data-view="chemi" aria-pressed="${view === 'chemi'}">Chemiluminescence</button><button type="button" data-view="color" aria-pressed="${view === 'color'}" ${ent.color ? '' : 'disabled'}>Colorimetric</button><button type="button" data-view="overlay" aria-pressed="${view === 'overlay'}" ${ent.color ? '' : 'disabled'}>Overlay</button></div>
          <button class="btn sm" data-mode="box" aria-pressed="${W.mode === 'box'}">${m.rect ? 'Redraw the box' : 'Box the bands'}</button>
          <button class="btn sm" data-mode="marks" aria-pressed="${W.mode === 'marks'}">Mark ladder bands (kDa)</button>
          ${m.custom ? '<button class="btn sm" id="wb-lreset">Reset lane widths</button>' : ''}
        </div>
        <div class="wb-stage" id="wb-stage">${imgs}<svg id="wb-ov" viewBox="0 0 ${pw} ${ph}" preserveAspectRatio="none" class="${W.mode ? 'drawing' : ''}" aria-hidden="true"></svg></div>
        <p class="small" style="margin:0">${hint}</p>
        <div class="wb-tools">
          <label class="small">Straighten <input type="range" id="wb-rot" min="-10" max="10" step="0.1" value="${ent.rotation}" aria-label="Straighten, degrees"> <span class="mono" id="wb-rot-v">${num(ent.rotation, 1)}°</span></label>
          <label class="small"><input type="checkbox" id="wb-inv" ${m.inverted ? 'checked' : ''}> The file has dark bands on a light background${ent.invert === 'auto' ? ' <span class="muted">(detected)</span>' : ''}</label>
        </div>
        <p class="small muted" style="margin:0">${esc(m.image.name)} · ${m.image.width}×${m.image.height} · ${m.image.bits}-bit${m.image.lossy ? ' JPEG' : ''}</p>
      </div>
      <div class="wb-right">
        <h3>Molecular weight</h3>
        <div class="setrow"><div class="lbl"><label for="wb-ladder">Ladder</label></div><select class="input" id="wb-ladder" style="flex:0 1 250px">${Object.keys(an.ladders).map((k) => `<option ${k === e.figure.ladder ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></div>
        ${marks.length ? marks.map((mk, i) => `<div class="wb-line"><input class="input" type="number" step="any" min="0" data-kda="${i}" value="${mk.kda}" aria-label="kDa of mark ${i + 1}" style="width:96px;flex:0 0 96px"> <span class="small">kDa</span><span class="small muted mono" style="flex:1">at y ${Math.round(mk.y)}</span><button class="icon-btn" data-mrm="${i}" aria-label="Remove the ${mk.kda} kDa mark" title="Remove">${ICON.x}</button></div>`).join('')
          : `<p class="small muted" style="margin:0">No marks yet: click “Mark ladder bands”, then the ladder bands around ${esc(p.name)}.</p>`}
        ${marks.length ? '<div><button class="btn sm" id="wb-mclear">Clear the marks</button></div>' : ''}
        <p class="small muted" style="margin:0">They appear as kDa labels beside this blot in the final figure, so they are needed on the replicate you show there.</p>
      </div></div>`;
  } else if (ent.color && !ent.chemi) {
    stage = `<div class="info">${ICON.info}<div>Add the chemiluminescence image to measure ${esc(p.name)} and to mark the ladder.</div></div>`;
  }
  return `${chips}
    <section class="card"><div class="card-head"><div><h2>${esc(p.name)} · ${esc(e.replicates[r])}</h2><p>${p.role === 'loading' ? 'The loading control: the other proteins of this replicate are divided by it, lane by lane.' : 'Measured, then divided by the loading control of the same replicate.'}</p></div></div>
      <div class="wb-slots">${slot('chemi', 'Chemiluminescence', 'The image that is measured: the 16-bit TIFF from the imager.')}${slot('color', 'Colorimetric (ladder)', 'The white-light image of the same membrane, for the molecular weights.')}</div>
      ${stage}</section>
    <div id="wb-results">${wbRepResultsHTML(r, an.replicates[r])}</div>`;
}

function wbRepResultsHTML(r, res) {
  const e = wbExp();
  const warn = res.warnings.length ? `<div class="info" style="align-items:flex-start">${ICON.warn}<div>${res.warnings.map((w) => `<div>${esc(w)}</div>`).join('')}</div></div>` : '';
  if (!res.results.length) return `<section class="card"><h2>${esc(e.replicates[r])}: graphs</h2>${warn}<p class="muted">Add each protein’s chemiluminescence image and box its bands; this replicate’s graphs appear here.</p></section>`;
  const ref = e.names[e.reference];
  const big = (v) => (v == null ? '–' : Math.round(v).toLocaleString());
  const lc = e.proteins.find((p) => p.role === 'loading');
  return `<section class="card"><div class="card-head"><div><h2>${esc(e.replicates[r])}: graphs</h2><p>Volume: each band’s summed intensity above background. ${res.results[0].normalised ? `Ratio: protein ÷ ${esc(lc ? lc.name : 'loading control')} in the same lane, shown relative to ${esc(ref)} (= 1.0).` : `Not divided by a loading control yet; shown relative to ${esc(ref)}.`}</p></div></div>
    ${warn}<div class="wb-repgrid">${res.results.map((t) => `<div class="wb-res">
      <div class="wb-chart">${wbRepChart(t, e)}</div>
      <div class="tablewrap"><table class="tbl"><thead><tr><th>Lane</th><th style="text-align:right">${esc(t.name)}</th>${t.normalised ? `<th style="text-align:right">${esc(lc.name)}</th><th style="text-align:right">Ratio</th>` : ''}<th style="text-align:right">Relative</th></tr></thead><tbody>
      ${t.lanes.map((x) => `<tr><td>${esc(x.name)}</td><td class="mono" style="text-align:right">${big(x.target)}</td>${t.normalised ? `<td class="mono" style="text-align:right">${big(x.loading)}</td><td class="mono" style="text-align:right">${x.ratio == null ? '–' : x.ratio.toPrecision(3)}</td>` : ''}<td class="mono" style="text-align:right"><strong>${x.relative == null ? '–' : x.relative.toFixed(2)}</strong></td></tr>`).join('')}</tbody></table></div></div>`).join('')}</div></section>`;
}

function wbRepChart(t, e) {
  const n = t.lanes.length, ref = e.names[e.reference];
  const long = e.names.some((s) => s.length > 5);
  const band = Math.max(30, Math.min(56, 300 / n)), L = 56, R = 14, T = 30, B = long ? 80 : 40, ph = 170;
  const Wd = L + R + n * band, Hd = T + ph + B;
  const vals = t.lanes.map((x) => x.relative);
  const { ymax, ticks } = niceTicks(Math.max(1, ...vals.filter((v) => v != null)) * 1.12, 4);
  const sy = (v) => T + ph - (v / ymax) * ph;
  let s = svgOpen(Wd, Hd, `${t.name} per lane, relative to ${ref}`);
  s += `<text x="${L}" y="16" font-size="12" font-weight="bold" fill="#000">${esc(t.name)}</text>`;
  s += yAxis(L, T, T + ph, ticks, sy, (v) => (+v.toFixed(2)).toString());
  s += `<path d="M${L} ${T + ph}H${L + n * band}" stroke="#000"/><path d="M${L} ${r1(sy(1))}H${L + n * band}" stroke="#888" stroke-dasharray="4 3"/>`;
  t.lanes.forEach((x, i) => {
    const cx = L + (i + 0.5) * band, bw = band * 0.62;
    if (x.relative != null) {
      const y = sy(x.relative);
      s += `<rect x="${r1(cx - bw / 2)}" y="${r1(y)}" width="${r1(bw)}" height="${r1(T + ph - y)}" fill="${i === e.reference ? '#9AA9BE' : '#4F72A8'}"/><text x="${r1(cx)}" y="${r1(y - 4)}" font-size="9" text-anchor="middle" fill="#000">${x.relative.toFixed(2)}</text>`;
    }
    const nm = esc(shortName(x.name, 16));
    s += long ? `<text transform="translate(${r1(cx + 3)} ${T + ph + 11}) rotate(-45)" font-size="10" text-anchor="end" fill="#000">${nm}</text>` : `<text x="${r1(cx)}" y="${T + ph + 15}" font-size="10" text-anchor="middle" fill="#000">${nm}</text>`;
  });
  return s + '</svg>';
}

// the picture with its box, lanes and kDa marks
function wbUnit() {
  const svg = $('#wb-ov'), img = $('#wb-stage img');
  const shown = img ? img.getBoundingClientRect().width : 0;
  return shown > 20 ? svg.viewBox.baseVal.width / shown : 1;
}

function wbDrawOverlay(r) {
  const W = S.wb, svg = $('#wb-ov');
  if (!svg) return;
  const e = wbExp(), pid = W.pid, ent = wbEnt(r, pid), m = W.an.replicates[r].rows[pid];
  if (!ent || !m) return;
  const f = m.factor, u = wbUnit(), col = wbColor(e, pid), vbw = svg.viewBox.baseVal.width;
  const d = W.drag;
  let s = '';
  (ent.marks || []).forEach((mk) => {
    const y = mk.y / f;
    s += `<path d="M0 ${y}H${vbw}" stroke="${WB_MARK}" stroke-width="1" stroke-dasharray="6 4" vector-effect="non-scaling-stroke" pointer-events="none"/><text x="${4 * u}" y="${y - 3 * u}" font-size="${11 * u}" fill="${WB_MARK}" stroke="#000" stroke-width="${2.5 * u}" paint-order="stroke" pointer-events="none">${mk.kda} kDa</text>`;
  });
  if (d && d.mode === 'new') {
    const [x0, y0, x1, y1] = d.rect;
    s += `<rect x="${Math.min(x0, x1)}" y="${Math.min(y0, y1)}" width="${Math.abs(x1 - x0)}" height="${Math.abs(y1 - y0)}" fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>`;
  } else if (ent.rect) {
    const rect = d && (d.mode === 'move' || d.mode === 'resize') ? d.rect : ent.rect.map((v) => v / f);
    const [x0, y0, x1, y1] = rect;
    s += `<rect class="wb-box" data-box="1" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" fill="rgba(0,0,0,0.001)" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke"/>`;
    if (!(d && d.mode === 'resize')) {
      const dx = d && d.mode === 'move' ? rect[0] - d.orig[0] : 0;
      const lanes = d && d.mode === 'lane' ? d.lanes : (m.lanes || []).map((ln) => [ln.x0 / f, ln.x1 / f]);
      lanes.forEach(([a, b], k) => {
        a += dx; b += dx;
        const ln = m.lanes && m.lanes[k];
        s += `<rect x="${a}" y="${y0}" width="${b - a}" height="${y1 - y0}" fill="none" stroke="${col}" stroke-width="1" stroke-dasharray="4 3" vector-effect="non-scaling-stroke" pointer-events="none"/>`;
        s += `<text x="${(a + b) / 2}" y="${y0 - 5 * u}" font-size="${11 * u}" text-anchor="middle" fill="${col}" stroke="#fff" stroke-width="${2.5 * u}" paint-order="stroke" pointer-events="none">${k + 1}</text>`;
        if (ln && ln.saturated >= 3 && !d) s += `<rect x="${a}" y="${y1 + 2 * u}" width="${b - a}" height="${3 * u}" fill="#E5486E" pointer-events="none"/>`;
        if (!W.mode && !(d && d.mode === 'move')) ['l', 'r'].forEach((side) => {
          const x = side === 'l' ? a : b;
          s += `<rect class="wb-le" data-le="${k}:${side}" x="${x - 3 * u}" y="${y0 + (y1 - y0) * 0.3}" width="${6 * u}" height="${(y1 - y0) * 0.4}" rx="${2 * u}" fill="${col}" stroke="#000" stroke-width="1" vector-effect="non-scaling-stroke"/>`;
        });
      });
    }
    if (!W.mode) {
      const hs = 9 * u;
      [['nw', x0, y0], ['ne', x1, y0], ['sw', x0, y1], ['se', x1, y1]].forEach(([h, x, y]) => {
        s += `<rect class="wb-h" data-h="${h}" x="${x - hs / 2}" y="${y - hs / 2}" width="${hs}" height="${hs}" fill="${col}" stroke="#000" stroke-width="1" vector-effect="non-scaling-stroke"/>`;
      });
    }
  }
  svg.innerHTML = s;
}

function wbPoint(ev) {
  const svg = $('#wb-ov');
  const pt = svg.createSVGPoint();
  pt.x = ev.clientX; pt.y = ev.clientY;
  const p = pt.matrixTransform(svg.getScreenCTM().inverse());
  const vb = svg.viewBox.baseVal;
  return [clamp(p.x, 0, vb.width), clamp(p.y, 0, vb.height)];
}

function wbBindStage(r) {
  const W = S.wb, svg = $('#wb-ov');
  if (!svg) return;
  const e = wbExp(), ent = wbEnt(r, W.pid), m = W.an.replicates[r].rows[W.pid], f = m.factor;
  svg.onpointerdown = (ev) => {
    const p = wbPoint(ev), ds = ev.target.dataset || {};
    if (W.mode === 'marks') {
      const ladder = W.an.ladders[e.figure.ladder] || [];
      const y = Math.round(p[1] * f * 10) / 10;
      const above = (ent.marks || []).filter((mk) => mk.y < y).sort((a, b) => a.y - b.y);
      const last = above.length ? above[above.length - 1].kda : null;
      const next = last == null ? ladder[0] : (ladder.find((v) => v < last) ?? ladder[ladder.length - 1]);
      wbSave(() => { ent.marks = (ent.marks || []).concat([{ y, kda: next || 1 }]); });
      return;
    }
    if (W.mode === 'box') W.drag = { mode: 'new', start: p, rect: [p[0], p[1], p[0], p[1]] };
    else if (ds.h) W.drag = { mode: 'resize', corner: ds.h, rect: ent.rect.map((v) => v / f) };
    else if (ds.le) {
      const [k, side] = ds.le.split(':');
      W.drag = { mode: 'lane', k: +k, side, lanes: m.lanes.map((ln) => [ln.x0 / f, ln.x1 / f]) };
    } else if (ds.box) W.drag = { mode: 'move', start: p, orig: ent.rect.map((v) => v / f), rect: ent.rect.map((v) => v / f) };
    else return;
    svg.setPointerCapture(ev.pointerId);
    ev.preventDefault();
  };
  svg.onpointermove = (ev) => {
    const d = W.drag;
    if (!d) return;
    const p = wbPoint(ev), vb = svg.viewBox.baseVal;
    if (d.mode === 'new') d.rect = [d.start[0], d.start[1], p[0], p[1]];
    else if (d.mode === 'move') {
      const [x0, y0, x1, y1] = d.orig;
      const dx = clamp(p[0] - d.start[0], -x0, vb.width - x1), dy = clamp(p[1] - d.start[1], -y0, vb.height - y1);
      d.rect = [x0 + dx, y0 + dy, x1 + dx, y1 + dy];
    } else if (d.mode === 'resize') {
      if (d.corner.includes('w')) d.rect[0] = p[0]; else d.rect[2] = p[0];
      if (d.corner.includes('n')) d.rect[1] = p[1]; else d.rect[3] = p[1];
    } else if (d.mode === 'lane') {
      const ln = d.lanes[d.k], rx = ent.rect.map((v) => v / f);
      if (d.side === 'l') ln[0] = clamp(p[0], rx[0], ln[1] - 2); else ln[1] = clamp(p[0], ln[0] + 2, rx[2]);
    }
    wbDrawOverlay(r);
  };
  svg.onpointerup = () => {
    const d = W.drag;
    if (!d) return;
    W.drag = null;
    if (d.mode === 'lane') return wbSave(() => { ent.lanes = d.lanes.map(([a, b]) => [Math.round(a * f), Math.round(b * f)]); });
    const [a, b, c, g] = d.rect;
    const rect = [Math.min(a, c), Math.min(b, g), Math.max(a, c), Math.max(b, g)];
    if (rect[2] - rect[0] < 6 || rect[3] - rect[1] < 4) { wbDrawOverlay(r); return; }  // a click, not a box
    const dx = d.mode === 'move' ? Math.round((rect[0] - d.orig[0]) * f) : 0;
    wbSave(() => {
      ent.rect = rect.map((v) => Math.round(v * f));
      if (d.mode === 'move' && ent.lanes) ent.lanes = ent.lanes.map(([l, rr]) => [l + dx, rr + dx]);
      else if (d.mode !== 'move') ent.lanes = null;
      if (d.mode === 'new') W.mode = null;
    });
  };
}

function wbBindReplicate(r) {
  const W = S.wb, e = wbExp();
  const ap = $('#wb-addp'); if (ap) ap.onclick = () => wbAddProtein();
  if (!e.proteins.length) return;
  const pid = W.pid, ent = wbEnt(r, pid);
  $$('[data-pid]').forEach((b) => b.onclick = () => { W.pid = b.dataset.pid; W.mode = null; renderBlots(); });
  $$('[data-add]').forEach((b) => b.onclick = async () => {
    try {
      const res = await api('blot_add_image', { name: e.name, rep: r, pid, kind: b.dataset.add });
      if (res.cancelled) return;
      W.an = res;
      if (b.dataset.add === 'chemi' && !(wbEnt(r, pid) || {}).rect) W.mode = 'box';
      if (b.dataset.add === 'color') W.view = 'overlay';
      renderBlots();
    } catch (err) { fail(err); }
  });
  $$('[data-del]').forEach((b) => b.onclick = async () => {
    if (!(await wbConfirm(`Remove this ${b.dataset.del === 'chemi' ? 'chemiluminescence' : 'colorimetric'} image from ${e.replicates[r]}?`))) return;
    try { W.an = await api('blot_remove_image', { name: e.name, rep: r, pid, kind: b.dataset.del }); renderBlots(); } catch (err) { fail(err); }
  });
  if (!ent || !$('#wb-ov')) return;
  $$('[data-view]').forEach((b) => b.onclick = () => { W.view = b.dataset.view; renderBlots(); });
  $$('[data-mode]').forEach((b) => b.onclick = () => { W.mode = W.mode === b.dataset.mode ? null : b.dataset.mode; if (W.mode === 'marks' && ent.color && W.view === 'chemi') W.view = 'overlay'; renderBlots(); });
  const lr = $('#wb-lreset'); if (lr) lr.onclick = () => wbSave(() => { ent.lanes = null; });
  const rot = $('#wb-rot');
  rot.oninput = () => { $('#wb-rot-v').textContent = num(+rot.value, 1) + '°'; };
  rot.onchange = () => wbSave(() => { ent.rotation = +rot.value; });
  $('#wb-inv').onchange = (ev) => wbSave(() => { ent.invert = ev.target.checked; });
  $('#wb-ladder').onchange = (ev) => wbSave((x) => { x.figure.ladder = ev.target.value; });
  $$('[data-kda]').forEach((el) => el.onchange = () => wbSave(() => { ent.marks[+el.dataset.kda].kda = +el.value || 0; ent.marks = ent.marks.filter((mk) => mk.kda > 0); }));
  $$('[data-mrm]').forEach((b) => b.onclick = () => wbSave(() => { ent.marks.splice(+b.dataset.mrm, 1); }));
  const mc = $('#wb-mclear'); if (mc) mc.onclick = () => wbSave(() => { ent.marks = []; });
  wbDrawOverlay(r);
  $$('#wb-stage img').forEach((im) => { im.onload = () => wbDrawOverlay(r); });
  wbBindStage(r);
}

// ---------------------------------------------------------------- final figure
function wbFinalHTML() {
  const W = S.wb, e = wbExp(), an = W.an;
  const lc = e.proteins.find((p) => p.role === 'loading');
  const figById = Object.fromEntries(an.figure.map((x) => [x.id, x]));
  const picks = e.proteins.map((p) => {
    const fx = figById[p.id];
    if (!fx) return `<div class="wb-line"><span class="wb-sw" style="background:${wbColor(e, p.id)}"></span><strong style="flex:1">${esc(p.name)}</strong><span class="small muted">No image with a box yet</span></div>`;
    return `<div class="wb-pick"><div class="wb-line"><span class="wb-sw" style="background:${wbColor(e, p.id)}"></span><strong>${esc(p.name)}</strong>${p.role === 'loading' ? ' <span class="small muted">loading control</span>' : ''}</div>
      <div class="wb-line wb-sub"><label class="small" for="wb-pk-${p.id}" style="width:70px">Blot from</label><select class="input" id="wb-pk-${p.id}" data-pick="${p.id}" style="flex:1 1 auto;max-width:220px">${fx.choices.map((r) => `<option value="${r}" ${r === fx.replicate ? 'selected' : ''}>${esc(e.replicates[r])}</option>`).join('')}</select></div>
      <div class="wb-line wb-sub"><label class="small" for="wb-st-${p.id}" style="width:70px">Contrast</label><input type="range" id="wb-st-${p.id}" data-str="${p.id}" min="0.5" max="3" step="0.1" value="${fx.strength}">
      <span class="small ${fx.marks.length ? 'muted' : 'wb-warn'}">${fx.marks.length ? `${fx.marks.length} kDa marks` : `No kDa marks on ${esc(e.replicates[fx.replicate])}’s image`}</span></div></div>`;
  }).join('');
  const sum = an.summary;
  const errName = e.figure.error === 'sem' ? 'SEM' : 'SD';
  const table = sum.length ? `<div class="tablewrap"><table class="tbl"><thead><tr><th>Protein</th><th>Lane</th><th style="text-align:right">n</th><th style="text-align:right">Mean ± ${errName}</th><th style="text-align:right">p</th><th>Each replicate</th></tr></thead><tbody>
    ${sum.map((t) => t.lanes.map((x, i) => `<tr><td>${i === 0 ? `<strong>${esc(t.name)}</strong>` : ''}</td><td>${esc(x.name)}</td><td class="mono" style="text-align:right">${x.n}</td><td class="mono" style="text-align:right">${x.mean == null ? '–' : x.mean.toFixed(2)}${x[e.figure.error] != null ? ` ± ${x[e.figure.error].toFixed(2)}` : ''}</td><td class="mono" style="text-align:right">${x.p == null ? '–' : x.p < 0.001 ? '<0.001' : x.p.toFixed(3)}</td><td class="mono small">${x.values.map((v) => v.toFixed(2)).join(', ')}</td></tr>`).join('')).join('')}</tbody></table></div>` : '';
  const nmax = Math.max(0, ...sum.map((t) => t.n));
  const legend = sum.some((t) => t.n) ? `Representative western blots of ${e.proteins.map((p) => esc(p.name)).join(', ')} with molecular weights in kDa. ${sum.map((t) => esc(t.name)).join(' and ')} band intensities normalised to ${esc(lc ? lc.name : 'the loading control')} and shown relative to ${esc(e.names[e.reference])}; bars: mean ± ${errName} of n = ${nmax} independent experiments${e.figure.points ? ', dots: each experiment' : ''}.${e.figure.stats === 'ttest' ? ' * p < 0.05, ** p < 0.01, *** p < 0.001: one-sample t-test of log2(relative intensity) against 0, per lane.' : ''}` : '';
  const ms = an.checklist.missing;
  const missing = ms.length ? `<div class="info" style="align-items:flex-start">${ICON.warn}<div><strong>Still missing (${ms.length}):</strong> ${ms.slice(0, 5).map((m) => esc(m.text)).join('; ')}${ms.length > 5 ? '; …' : ''} <button type="button" class="linkbtn" data-tab-go="overview">See the checklist</button></div></div>` : '';
  return `${missing}<div class="wb-grid">
    <section class="card wb-figctl"><h2>Figure</h2>
      <p class="small muted" style="margin:0">Choose which replicate’s blot each protein shows. The graphs average every replicate.</p>
      ${picks}
      <h3 style="margin-top:8px">Graphs</h3>
      <div class="setrow"><div class="lbl"><label>Error bars</label></div><div class="seg" role="group" aria-label="Error bars"><button type="button" data-err="sd" aria-pressed="${e.figure.error === 'sd'}">SD</button><button type="button" data-err="sem" aria-pressed="${e.figure.error === 'sem'}">SEM</button></div></div>
      <label class="small"><input type="checkbox" id="wb-pts" ${e.figure.points ? 'checked' : ''}> Show each replicate as a dot</label>
      <label class="small"><input type="checkbox" id="wb-stats" ${e.figure.stats === 'ttest' ? 'checked' : ''}> Show significance against ${esc(e.names[e.reference])} (one-sample t-test of log2 ratios)</label>
    </section>
    <section class="card wb-figprev"><div class="card-head"><div><h2>Final figure</h2><p>A TIFF is what most journals ask for; the SVG stays sharp at any size in Illustrator, PowerPoint or Word. Insert it at 100%: the text is then 7–9 pt.</p></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">${rasterChooser()}<select class="input" id="wb-dpi" aria-label="Resolution" style="width:auto">${[300, 600].map((d) => `<option value="${d}" ${e.figure.dpi === d ? 'selected' : ''}>${d} dpi</option>`).join('')}</select><button class="btn primary" id="wb-figsave">${ICON.down} Save ${figFilesLabel()}</button></div></div>
      <div class="small muted" id="wb-figsize"></div>
      <div class="wb-fig" id="wb-fig"><p class="muted">Building the figure…</p></div>
      ${legend ? `<div><div class="small muted" style="margin-bottom:4px">A legend to start from:</div><p class="wb-legend">${legend}</p></div>` : ''}
    </section></div>
    ${table ? `<section class="card"><h2>Averages</h2>${table}</section>` : ''}
    <section class="card"><div class="card-head"><div><h2>Uncropped blots</h2><p>Most journals ask for the full, uncropped blot behind every cropped one, as a supplementary figure or source data. This sheet shows every replicate’s whole chemiluminescence image with the same contrast as the figure: a solid box marks the part shown in the figure, a dashed box the bands measured, with lane numbers and kDa.</p></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="wb-uncshow">Preview</button><button class="btn" id="wb-uncsave">${ICON.down} Save uncropped blots</button></div></div>
      <div class="wb-fig" id="wb-unc" hidden></div></section>`;
}

function wbBindFinal() {
  const W = S.wb, e = wbExp();
  $$('[data-pick]').forEach((el) => el.onchange = () => wbSave((x) => { x.figure.pick[el.dataset.pick] = +el.value; }));
  $$('[data-str]').forEach((el) => el.onchange = () => wbSave((x) => { x.figure.strength[el.dataset.str] = +el.value; }));
  $$('[data-err]').forEach((b) => b.onclick = () => wbSave((x) => { x.figure.error = b.dataset.err; }));
  $('#wb-pts').onchange = (ev) => wbSave((x) => { x.figure.points = ev.target.checked; });
  $('#wb-stats').onchange = (ev) => wbSave((x) => { x.figure.stats = ev.target.checked ? 'ttest' : 'none'; });
  $$('[data-tab-go]').forEach((b) => b.onclick = () => { W.tab = 'overview'; renderBlots(); });
  bindRasterChooser(() => { const b = $('#wb-figsave'); if (b) b.innerHTML = `${ICON.down} Save ${figFilesLabel()}`; });
  $('#wb-dpi').onchange = (ev) => wbSave((x) => { x.figure.dpi = +ev.target.value; });
  $('#wb-figsave').onclick = () => {
    if (!W.figSvg) return toast('The figure is still being built.');
    wbSaveSheet(W.figSvg, W.figRaster, `${e.name} figure`, 'the figure');
  };
  $('#wb-uncshow').onclick = async () => {
    const host = $('#wb-unc');
    host.hidden = false; host.innerHTML = '<p class="muted">Building the sheet…</p>';
    try { const u = await wbBuildUncropped(); host.innerHTML = u ? u.svg : '<p class="muted">No chemiluminescence images yet.</p>'; } catch (err) { host.innerHTML = `<p class="muted">Could not build the sheet: ${esc(err.message || String(err))}</p>`; }
  };
  $('#wb-uncsave').onclick = async () => {
    const b = $('#wb-uncsave'); b.disabled = true;
    try {
      const u = await wbBuildUncropped();
      if (!u) return toast('No chemiluminescence images yet.');
      await wbSaveSheet(u.svg, u.raster, `${e.name} uncropped blots`, 'the uncropped blots');
    } catch (err) { fail(err); } finally { b.disabled = false; }
  };
  wbBuildFigure();
}

async function wbSaveSheet(svg, raster, fig, what) {
  const e = wbExp(), dpi = e.figure.dpi || 300;
  let png = null;
  try { png = await wbFigPng(raster, dpi / 96); } catch (err) { /* the SVG is still saved */ }
  try {
    const r = await api('blot_save_figure', { name: e.name, fig, svg: '<?xml version="1.0" encoding="UTF-8"?>\n' + svg, png, raster: figRaster(), dpi });
    toast(png ? `Saved ${what} (${figFilesLabel()}, ${dpi} dpi).` : `Saved ${what} as SVG (it could not be drawn as a picture here).`, { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 });
  } catch (err) { fail(err); }
}

// the part of a blot that goes in the figure: the lanes' width, and the box's height reaching the nearest
// ladder band above and below when none is inside it
function wbStripBox(fx) {
  const n = wbExp().lanes, c = fx.centers;
  const pitch = n > 1 ? (c[n - 1] - c[0]) / (n - 1) : fx.rect[2] - fx.rect[0];
  let y0 = fx.rect[1], y1 = fx.rect[3];
  if (!fx.marks.some((mk) => mk.y >= y0 && mk.y <= y1) && fx.marks.length) {
    const h = y1 - y0;
    const up = fx.marks.filter((mk) => mk.y < y0 && y0 - mk.y <= 2.5 * h).pop();
    const dn = fx.marks.find((mk) => mk.y > y1 && mk.y - y1 <= 2.5 * h);
    if (up) y0 = up.y - 4;
    if (dn) y1 = dn.y + 4;
  }
  return { box: [c[0] - pitch / 2, y0, c[n - 1] + pitch / 2, y1], pitch };
}

async function wbCrop(fx, box, levels = null) {
  const W = S.wb, e = wbExp();
  const ent = wbEnt(fx.replicate, fx.id);
  const key = [fx.id, fx.replicate, ent.chemi.file, ent.rotation, ent.invert, ...box.map((v) => Math.round(v)), ...(levels || []).map((v) => Math.round(v)), fx.strength].join('|');
  if (W.crops[key]) return W.crops[key];
  let q = `/api/blot_crop?name=${encodeURIComponent(e.name)}&rep=${fx.replicate}&pid=${fx.id}&x0=${box[0]}&y0=${box[1]}&x1=${box[2]}&y1=${box[3]}&s=${fx.strength}`;
  if (levels) q += `&lx0=${levels[0]}&ly0=${levels[1]}&lx1=${levels[2]}&ly1=${levels[3]}`;
  const resp = await fetch(q);
  if (!resp.ok) throw new Error(await resp.text());
  const blob = await resp.blob();
  const url = await new Promise((res) => { const rd = new FileReader(); rd.onload = () => res(rd.result); rd.readAsDataURL(blob); });
  W.crops[key] = url;
  return url;
}

// the publication figure: blot strips (lane names on top, protein names on the left, kDa on the right),
// then one bar graph per protein (mean ± SD or SEM, dots per replicate)
async function wbBuildFigure() {
  const W = S.wb, e = wbExp(), an = W.an, host = $('#wb-fig');
  const n = e.lanes;
  const strips = e.proteins.map((p) => an.figure.find((x) => x.id === p.id)).filter(Boolean);
  const sum = an.summary.filter((t) => t.n);
  if (!strips.length && !sum.length) { host.innerHTML = '<p class="muted">Add images and box the bands in the replicates; the figure appears here.</p>'; W.figSvg = null; return; }
  const ver = ++W.figVer;
  const P = clamp(Math.round(300 / n), 26, 44);        // lane pitch in the figure (px at 96 dpi)
  const nameW = 8 + Math.max(40, ...strips.map((x) => x.name.length * 6.2));
  const longest = Math.max(...e.names.map((s) => s.length));
  const top = strips.length ? 14 + Math.min(130, longest * 4.6) : 0;
  const X0 = nameW + 8, stripW = n * P;
  let y = top, parts = '', imgs = '', kdaW = 0;
  const rasters = [];
  try {
    for (const fx of strips) {
      const { box, pitch } = wbStripBox(fx);
      const a = P / pitch;                                 // figure px per image px
      const y0 = box[1], y1 = box[3];
      const url = await wbCrop(fx, box);
      if (ver !== W.figVer) return;
      const h = Math.max(12, (y1 - y0) * a);
      parts += `<text x="${nameW}" y="${r1(y + h / 2 + 4)}" font-size="11" text-anchor="end" fill="#000">${esc(fx.name)}</text>`;
      imgs += `<image xlink:href="${url}" x="${X0}" y="${r1(y)}" width="${stripW}" height="${r1(h)}" preserveAspectRatio="none"/>`;
      rasters.push({ url, x: X0, y, w: stripW, h });
      parts += `<rect x="${X0}" y="${r1(y)}" width="${stripW}" height="${r1(h)}" fill="none" stroke="#000" stroke-width="0.75"/>`;
      const inside = fx.marks.filter((mk) => mk.y >= y0 && mk.y <= y1).sort((u, v) => u.y - v.y);
      const ly = wbSpread(inside.map((mk) => y + (mk.y - y0) * a), 10.5);
      inside.forEach((mk, i) => {
        const my = y + (mk.y - y0) * a;
        parts += `<path d="M${X0 + stripW} ${r1(my)}h4l2 ${r1(ly[i] - my)}h1" fill="none" stroke="#000" stroke-width="0.75"/><text x="${X0 + stripW + 9}" y="${r1(ly[i] + 3.5)}" font-size="9.5" fill="#000">${+mk.kda} kDa</text>`;
        kdaW = Math.max(kdaW, 14 + `${+mk.kda} kDa`.length * 5.6);
      });
      y += h + 7;
    }
  } catch (err) { host.innerHTML = `<p class="muted">Could not build the figure: ${esc(err.message || String(err))}</p>`; W.figSvg = null; return; }
  let lanes = '';
  if (strips.length) e.names.forEach((nm, i) => { lanes += `<text transform="translate(${r1(X0 + (i + 0.5) * P - 2)} ${top - 6}) rotate(-45)" font-size="10.5" fill="#000">${esc(nm)}</text>`; });
  const gBand = clamp(Math.round(240 / n), 22, 40), gL = 52, gT = 22, gH = 150;
  const gB = longest > 4 ? 18 + Math.min(80, longest * 5.2) : 26;
  const gW = gL + n * gBand + 10;
  const gy0 = strips.length ? y + 22 : 0;
  const graphH = gT + gH + gB;
  const perRow = Math.max(1, Math.floor((WB_PAGE + 24) / (gW + 24)));
  const lc = e.proteins.find((p) => p.role === 'loading');
  const err = e.figure.error;
  let graphs = '';
  sum.forEach((t, k) => {
    const gx = (k % perRow) * (gW + 24), gy = gy0 + Math.floor(k / perRow) * (graphH + 10);
    const hi = Math.max(1, ...t.lanes.map((x) => (x.mean || 0) + (x[err] || 0)), ...(e.figure.points ? t.lanes.flatMap((x) => x.values) : []));
    const { ymax, ticks } = niceTicks(hi * 1.18, 4);
    const sy = (v) => gy + gT + gH - (v / ymax) * gH;
    let g = `<text x="${gx + gL}" y="${gy + 12}" font-size="11.5" font-weight="bold" fill="#000">${esc(t.name)}</text>`;
    g += yAxis(gx + gL, gy + gT, gy + gT + gH, ticks, sy, (v) => (+v.toFixed(2)).toString());
    g += `<path d="M${gx + gL} ${gy + gT + gH}H${gx + gL + n * gBand}" stroke="#000"/>`;
    g += `<text transform="translate(${gx + 11} ${gy + gT + gH / 2}) rotate(-90)" font-size="10" text-anchor="middle" fill="#000">${esc(shortName(`${t.name} / ${lc ? lc.name : 'loading'}`, 30))}</text>`;
    g += `<text transform="translate(${gx + 23} ${gy + gT + gH / 2}) rotate(-90)" font-size="9" text-anchor="middle" fill="#000">(relative to ${esc(shortName(e.names[e.reference], 14))})</text>`;
    t.lanes.forEach((x, i) => {
      const cx = gx + gL + (i + 0.5) * gBand, bw = gBand * 0.6;
      if (x.mean != null) {
        const yb = sy(x.mean), ev = x[err];
        g += `<rect x="${r1(cx - bw / 2)}" y="${r1(yb)}" width="${r1(bw)}" height="${r1(gy + gT + gH - yb)}" fill="${i === e.reference ? '#BDBDBD' : '#595959'}"/>`;
        if (ev) {
          const ya = sy(x.mean + ev), yc = sy(Math.max(0, x.mean - ev));
          g += `<path d="M${r1(cx)} ${r1(ya)}V${r1(yc)}M${r1(cx - 4)} ${r1(ya)}h8" stroke="#000" stroke-width="1"/>`;
        }
        if (e.figure.points) x.values.forEach((v, j) => { g += `<circle cx="${r1(cx + (j - (x.values.length - 1) / 2) * 3.4)}" cy="${r1(sy(v))}" r="2.1" fill="#fff" stroke="#000" stroke-width="0.8"/>`; });
        if (e.figure.stats === 'ttest' && x.p != null && x.p < 0.05) {
          const stars = x.p < 0.001 ? '***' : x.p < 0.01 ? '**' : '*';
          g += `<text x="${r1(cx)}" y="${r1(sy(Math.max(x.mean + (ev || 0), ...(e.figure.points ? x.values : [0]))) - 4)}" font-size="11" text-anchor="middle" fill="#000">${stars}</text>`;
        }
      }
      const nm = esc(shortName(x.name, 14));
      g += longest > 4 ? `<text transform="translate(${r1(cx + 3)} ${gy + gT + gH + 10}) rotate(-45)" font-size="9.5" text-anchor="end" fill="#000">${nm}</text>`
        : `<text x="${r1(cx)}" y="${gy + gT + gH + 14}" font-size="9.5" text-anchor="middle" fill="#000">${nm}</text>`;
    });
    graphs += g;
  });
  const rowsG = Math.ceil(sum.length / perRow);
  const blotW = strips.length ? Math.max(X0 + stripW + kdaW, X0 + stripW + longest * 4.6) : 0;
  const Wd = Math.ceil(Math.max(blotW, sum.length ? Math.min(sum.length, perRow) * (gW + 24) - 24 : 0) + 6);
  const Hd = Math.ceil((sum.length ? gy0 + rowsG * (graphH + 10) - 10 : y) + 4);
  const open = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 ${Wd} ${Hd}" width="${Wd}" height="${Hd}" font-family="${FF}" role="img" aria-label="${esc(e.name)}: western blots and band intensities">`;
  const svg = `${open}<rect width="${Wd}" height="${Hd}" fill="#fff"/>${imgs}${lanes}${parts}${graphs}</svg>`;
  W.figSvg = svg;
  // for PNG/TIFF: the strips are drawn straight onto the canvas and the rest on top as an SVG without
  // pictures (some browsers refuse to read back an SVG that contains pictures)
  W.figRaster = { w: Wd, h: Hd, strips: rasters, overlay: `${open}${lanes}${parts}${graphs}</svg>` };
  host.innerHTML = svg;
  const sz = $('#wb-figsize');
  if (sz) sz.textContent = wbSizeText(Wd, Hd);
}

// every replicate's whole chemiluminescence image, as journals ask for: the same contrast as the figure, a
// solid box around what the figure shows, a dashed one around the bands measured, lane numbers and kDa
async function wbBuildUncropped() {
  const W = S.wb, e = wbExp(), an = W.an;
  const figById = Object.fromEntries(an.figure.map((x) => [x.id, x]));
  const cells = [];
  e.proteins.forEach((p) => e.replicates.forEach((_, r) => {
    const m = ((an.replicates[r] || {}).rows || {})[p.id], ent = wbEnt(r, p.id);
    if (m && ent && ent.chemi) cells.push({ p, r, m, ent });
  }));
  if (!cells.length) return null;
  const CW = 170, KW = 46, GAP = 18, TH = 16, MAXH = 230;
  const cols = Math.max(1, Math.min(e.replicates.length, Math.floor((WB_PAGE + GAP) / (CW + KW + GAP))));
  let y = 26, imgs = '', parts = `<text x="0" y="14" font-size="11.5" font-weight="bold" fill="#000">${esc(e.name)}: uncropped blots</text>`;
  const strips = [];
  for (const p of e.proteins) {
    const pc = cells.filter((c) => c.p.id === p.id);
    for (let k = 0; k < pc.length; k += cols) {
      let rowH = 0;
      for (const [j, c] of pc.slice(k, k + cols).entries()) {
        const x = j * (CW + KW + GAP), im = c.m.image;
        let a = CW / im.width;
        if (im.height * a > MAXH) a = MAXH / im.height;
        const w = im.width * a, h = im.height * a, top = y + TH;
        const fx = figById[p.id], inFig = !!fx && fx.replicate === c.r;
        const sb = inFig ? wbStripBox(fx).box : null;
        const url = await wbCrop({ id: p.id, replicate: c.r, strength: e.figure.strength[p.id] || 1 }, [0, 0, im.width, im.height], sb || c.m.rect || null);
        const rot = Math.abs(c.ent.rotation || 0) >= 0.05 ? ` · straightened ${(+c.ent.rotation).toFixed(1)}°` : '';
        parts += `<text x="${x}" y="${y + 10}" font-size="8.5" fill="#000"><tspan font-weight="bold">${esc(p.name)}</tspan> · ${esc(e.replicates[c.r])}${inFig ? ' (in the figure)' : ''}${rot}</text>`;
        imgs += `<image xlink:href="${url}" x="${x}" y="${r1(top)}" width="${r1(w)}" height="${r1(h)}" preserveAspectRatio="none"/>`;
        strips.push({ url, x, y: top, w, h });
        parts += `<rect x="${x}" y="${r1(top)}" width="${r1(w)}" height="${r1(h)}" fill="none" stroke="#000" stroke-width="0.6"/>`;
        const bx = (v) => r1(x + v * a), by = (v) => r1(top + v * a);
        if (c.m.rect) {
          const [x0, y0, x1, y1] = c.m.rect;
          parts += `<rect x="${bx(x0)}" y="${by(y0)}" width="${r1((x1 - x0) * a)}" height="${r1((y1 - y0) * a)}" fill="none" stroke="#1F5FBF" stroke-width="0.9" stroke-dasharray="3 2"/>`;
          (c.m.lanes || []).forEach((ln, i) => { parts += `<text x="${bx((ln.x0 + ln.x1) / 2)}" y="${r1(Math.max(top + 7, top + y0 * a - 2.5))}" font-size="6.5" text-anchor="middle" fill="#1F5FBF">${i + 1}</text>`; });
        }
        if (sb) parts += `<rect x="${bx(sb[0])}" y="${by(sb[1])}" width="${r1((sb[2] - sb[0]) * a)}" height="${r1((sb[3] - sb[1]) * a)}" fill="none" stroke="#D62828" stroke-width="1.2"/>`;
        const mks = [...(c.ent.marks || [])].sort((u, v) => u.y - v.y), ly = wbSpread(mks.map((mk) => top + mk.y * a), 8);
        mks.forEach((mk, i) => {
          const my = top + mk.y * a;
          parts += `<path d="M${r1(x + w)} ${r1(my)}h3l2 ${r1(ly[i] - my)}h1" fill="none" stroke="#000" stroke-width="0.7"/><text x="${r1(x + w + 8)}" y="${r1(ly[i] + 2.6)}" font-size="7" fill="#000">${+mk.kda} kDa</text>`;
        });
        rowH = Math.max(rowH, TH + h);
      }
      y += rowH + 14;
    }
  }
  const note = `Whole chemiluminescence images, dark bands on white, each with one linear contrast for the whole image, the same as in the figure; nothing else changed. Red box: the part shown in the figure. Dashed blue box: the bands measured. Lanes: ${e.names.map((nm, i) => `${i + 1} ${nm}`).join(', ')}.`;
  const lines = [];
  let ln = '';
  note.split(' ').forEach((wd) => { if ((ln + ' ' + wd).length > 140) { lines.push(ln); ln = wd; } else ln = ln ? `${ln} ${wd}` : wd; });
  lines.push(ln);
  lines.forEach((t, i) => { parts += `<text x="0" y="${r1(y + 4 + i * 11)}" font-size="8" fill="#000">${esc(t)}</text>`; });
  y += 4 + lines.length * 11;
  const Wd = Math.ceil(Math.max(cols * (CW + KW + GAP) - GAP, Math.min(WB_PAGE, 140 * 4.3)) + 4), Hd = Math.ceil(y + 4);
  const open = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 ${Wd} ${Hd}" width="${Wd}" height="${Hd}" font-family="${FF}" role="img" aria-label="${esc(e.name)}: uncropped blots">`;
  return { svg: `${open}<rect width="${Wd}" height="${Hd}" fill="#fff"/>${imgs}${parts}</svg>`, raster: { w: Wd, h: Hd, strips, overlay: `${open}${parts}</svg>` } };
}

// label positions for sorted ys, at least `gap` apart, kept centred on the marks they belong to
function wbSpread(ys, gap) {
  const out = [...ys];
  for (let it = 0; it < 20; it++) {
    let moved = false;
    for (let i = 1; i < out.length; i++) {
      const d = out[i] - out[i - 1];
      if (d < gap) { const m = (gap - d) / 2; out[i - 1] -= m; out[i] += m; moved = true; }
    }
    if (!moved) break;
  }
  return out;
}

const WB_PAGE = 692;   // a two-column journal page, 183 mm, in px at 96 dpi
function wbSizeText(w, h) {
  const mm = (v) => Math.round(v / 96 * 25.4);
  const W = mm(w);
  const fit = W <= 89 ? 'fits one column (89 mm)' : W <= 120 ? 'fits 1.5 columns (120 mm)' : W <= 183 ? 'fits two columns, the full page width (183 mm)'
    : 'wider than a journal page (183 mm): scaled down to fit, the text gets smaller';
  return `${W} × ${mm(h)} mm at 100%, ${fit}.`;
}

function wbImg(src) {
  return new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = () => rej(new Error('Could not draw the figure as a picture')); im.src = src; });
}

async function wbFigPng(R = S.wb.figRaster, scale = 300 / 96) {
  const cv = document.createElement('canvas');
  cv.width = Math.round(R.w * scale); cv.height = Math.round(R.h * scale);
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
  for (const st of R.strips) ctx.drawImage(await wbImg(st.url), st.x * scale, st.y * scale, st.w * scale, st.h * scale);
  ctx.drawImage(await wbImg('data:image/svg+xml;charset=utf-8,' + encodeURIComponent(R.overlay)), 0, 0, cv.width, cv.height);
  return cv.toDataURL('image/png');
}
