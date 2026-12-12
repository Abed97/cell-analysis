'use strict';

// ---------------------------------------------------------------- basics
const PH = ['G1', 'S', 'G2M'];
const PH_LABEL = ['G1', 'S', 'G2/M', 'Colourless'];
const PH_COL = ['#3FBF6A', '#E5486E', '#F2C94C', '#8C8C8C'];
const PH_TXT = ['#5FD487', '#F07C99', '#F2C94C', '#B4BAC2'];
const GATE_LABEL = ['G1', 'S', 'G2/M', 'Dim'];
const VIEWS = ['experiment', 'viewer', 'population', 'cells', 'figures', 'drugs', 'blots'];
const COLORS = ['#7AB0FF', '#F59E5B', '#C59BFF', '#5FD4C4', '#F27FB2', '#B8C46A', '#A0A8B2'];

const S = {
  st: null, view: 'experiment', polling: false, activeCond: null,
  v: { well: null, field: null, frame: 0, layers: new Set(['phase', 'red', 'green', 'bgsub', 'masks', 'cl']), ids: false, playing: false, sel: null,
       scatter: null, gg: null, gr: null, timer: null, cells: null, ver: 0, fps: 6, ow: (() => { try { return +localStorage.getItem('mitosight.ow') || 2; } catch (e) { return 2; } })() },
  fig: { data: null, ctx: null, colStyle: 'lines', every: null, log: true, mag: {}, axOpen: {} },
  pop: { metric: 'count_norm', scond: null, data: null, hidden: new Set(), colStyle: 'lines', dist: null },
  sc: { cond: null, sort: 'division', sel: null, data: null },
};

const main = document.getElementById('main');
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 1) => (v == null || !isFinite(v) ? '–' : (+v).toFixed(d).replace(/\.?0+$/, '') || '0');
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const r = await fetch('/api/' + path, opt);
  let j = {};
  try { j = await r.json(); } catch (e) { /* not json */ }
  if (!r.ok || (j && j.error)) throw new Error((j && j.error) || 'Request failed: ' + path);
  return j;
}

// The job's progress. A failed job reports its error in the progress itself: that is news to show,
// not a failed request (api() would throw on it, and the window would wait forever).
async function progressApi() {
  const r = await fetch('/api/progress');
  if (!r.ok) throw new Error('Request failed: progress');
  return r.json();
}

function toast(msg, opts = {}) {
  const box = document.getElementById('toast');
  const el = document.createElement('div');
  el.className = 'toast' + (opts.bad ? ' bad' : '');
  el.innerHTML = `<span>${esc(msg)}</span>`;
  if (opts.action) {
    const b = document.createElement('button');
    b.className = 'btn sm';
    b.textContent = opts.action.label;
    b.onclick = () => { opts.action.fn(); el.remove(); };
    el.appendChild(b);
  }
  box.appendChild(el);
  setTimeout(() => el.remove(), opts.ms || (opts.bad ? 9000 : 5000));
}
const fail = (e) => toast(e.message || String(e), { bad: true });

const ICON = {
  folder: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"></path></svg>',
  download: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"></path></svg>',
  check: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3FBF6A" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5L20 7"></path></svg>',
  warn: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#F2C94C" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l9.5 17h-19z"></path><path d="M12 10v4M12 17h.01"></path></svg>',
  info: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9CC2FF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 11v5M12 8h.01"></path></svg>',
  arrow: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"></path></svg>',
  down: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"></path></svg>',
  play: '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"></path></svg>',
  pause: '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1"></rect><rect x="14" y="5" width="4" height="14" rx="1"></rect></svg>',
  plus: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"></path></svg>',
  x: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"></path></svg>',
};

// ---------------------------------------------------------------- state & navigation
async function refreshState() {
  S.st = await api('state');
  document.getElementById('version').textContent = S.st.version;
  updateSteps();
  renderTopLeft();
  if (S.st.progress && S.st.progress.running) startPolling();
  return S.st;
}

function hasResults() { return !!(S.st && S.st.experiment && S.st.experiment.has_results); }

function updateSteps() {
  $$('.step').forEach((b) => {
    const v = b.dataset.view;
    b.classList.toggle('active', v === S.view);
    b.disabled = v !== 'experiment' && v !== 'drugs' && v !== 'blots' && !hasResults();  // drug ideas and blots need no experiment
    b.setAttribute('aria-current', v === S.view ? 'page' : 'false');
  });
}

function setView(v) {
  stopPlay();
  ixReset();
  S.view = v;
  updateSteps();
  render();
  main.scrollTop = 0;
  window.scrollTo(0, 0);
}

$$('.step').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));

function render() {
  try {
    if (S.view === 'viewer') return renderViewer();
    if (S.view === 'population') return renderPopulation();
    if (S.view === 'cells') return renderCells();
    if (S.view === 'figures') return renderFigures();
    if (S.view === 'drugs') return renderDrugs();
    if (S.view === 'blots') return renderBlots();
    return renderExperiment();
  } catch (e) { fail(e); }
}

function header(step, title, right = '') {
  return `<div class="head"><div class="title"><span class="eyebrow">Step ${step} of 6</span><h1>${title}</h1></div>${right}</div>`;
}

function needResults() {
  main.innerHTML = `<div class="empty"><h2>Run the analysis first</h2><p class="muted">Open an experiment and run the analysis on step 1. This screen fills in when it finishes.</p><button class="btn primary" id="go1">Go to Experiment</button></div>`;
  $('#go1').onclick = () => setView('experiment');
}

// ---------------------------------------------------------------- progress
// Progress is polled until the job ends. A failed request (the Mac slept, the page was
// suspended in the background) never stops the polling; it just tries again.
function startPolling(force = false) {
  if (S.polling && !force) return;
  S.polling = true;
  const gen = S.pollGen = (S.pollGen || 0) + 1;  // a restarted poller retires the old one
  let misses = 0;
  const tick = async () => {
    if (gen !== S.pollGen) return;
    let p;
    try { p = await progressApi(); misses = 0; } catch (e) {
      misses++;
      setTimeout(tick, Math.min(5000, 500 * 2 ** Math.min(misses, 4)));
      return;
    }
    if (gen !== S.pollGen) return;
    S.st.progress = p;
    S.lastProgressAt = Date.now();
    updateProgressUI(p);
    renderJobPill(p);
    if (p.running) { setTimeout(tick, 700); return; }
    S.polling = false;
    try { await refreshState(); } catch (e) { /* next poll catches up */ }
    if (p.job === 'drugdata' || p.job === 'predict') {
      if (p.error) toast((p.job === 'predict' ? 'Predicting failed: ' : 'Downloading the drug data failed: ') + p.error, { bad: true });
      else if (p.cancelled) toast('Cancelled.');
      else toast(p.job === 'predict' ? 'Predictions ready.' : 'Drug data downloaded.');
      if (p.job === 'predict') { api('drug_result', {}).then((r) => { if (r && r.rows) S.drugs.res = r; if (S.view === 'drugs') renderDrugs(); }).catch(() => {}); return; }
      if (S.view === 'drugs') renderDrugs();
      return;
    }
    if (p.job === 'addon') {
      if (p.error) toast('Installing the add-on failed: ' + p.error, { bad: true });
      else if (p.cancelled) toast('Cancelled.');
      else toast(`${p.experiment || 'The add-on'} is installed.`);
      if (S.modal === 'settings') renderAddonSettings();
      if (S.view === 'experiment') render();
      return;
    }
    const what = p.job === 'retrack' ? 'Re-tracking' : p.job === 'measure' || p.job === 'remask' ? 'Confluence' : p.job === 'focus' ? 'The blur check' : 'Analysis';
    if (p.job === 'focus' && p.stage === 'Done') { if (S.view === 'viewer') loadChecks(); toast('Checked every image for blur.'); return; }
    if (p.error) toast(`${what} failed: ` + p.error, { bad: true });
    else if (p.cancelled) toast('Cancelled.');
    else if (p.stage === 'Done' && p.job === 'remote') toast(`Finished for another Mac: ${p.experiment || 'an experiment'}.`);
    else if (p.stage === 'Done' && (p.job === 'measure' || p.job === 'remask')) toast('Confluence and colonies updated.');
    else if (p.stage === 'Done' && p.job !== 'demo') toast(`${what} finished.`, { action: hasResults() ? { label: 'View results', fn: () => setView('viewer') } : null });
    if (p.job === 'measure' || p.job === 'remask') { S.v.ver++; S.pop.dist = null; if (S.view !== 'experiment') render(); }
    if (S.view === 'experiment') render();
  };
  tick();
}

// safety net: if anything ever stops the polling while a job runs, pick it up again
setInterval(async () => {
  if (!S.st) return;
  if (S.polling) {  // a poller that has gone quiet for 15 s is replaced
    if (Date.now() - (S.lastProgressAt || Date.now()) > 15000) startPolling(true);
    return;
  }
  try { const p = await progressApi(); if (p.running) startPolling(); else renderJobPill(p); } catch (e) { /* offline */ }
  return;
}, 5000);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && S.st && S.st.progress && S.st.progress.running && Date.now() - (S.lastProgressAt || 0) > 3000) startPolling(true);
});

function renderJobPill(p) {
  const el = document.getElementById('job-pill');
  if (!el) return;
  if (!p || !p.running) {
    el.innerHTML = S.st && S.st.remote_worker ? `<span class="pill" title="Analyses sent from your other Macs through the shared folder run here. Keep Mitosight open; the screen may lock."><span class="dot" style="background:#7FD69B" aria-hidden="true"></span>Ready for your other Macs</span>` : '';
    return;
  }
  const pct = Math.round((p.fraction || 0) * 100);
  const waiting = p.remote && p.job !== 'remote' && !p.total && !p.fraction;  // not started on the other Mac yet
  const who = p.job === 'remote' ? `For another Mac: ` : p.remote && !waiting ? `On ${esc(p.where || 'the other Mac')}: ` : '';
  const what = waiting ? `Waiting for ${p.where || 'the other Mac'}` : (p.stage || 'Working');
  el.innerHTML = `<button class="pill" id="job-btn" style="cursor:pointer" title="${esc(p.experiment || '')} · ${esc(p.stage || 'Working')}: ${pct}%. Click to see details."><span class="spin-dot" aria-hidden="true"></span>${who}${esc(what)} <span class="mono">${pct}%</span><span class="minibar"><div style="width:${pct}%"></div></span></button>`;
  $('#job-btn').onclick = () => setView('experiment');
}

function fmtEta(s) {
  if (s == null || !isFinite(s)) return '';
  if (s < 60) return 'less than a minute left';
  const m = Math.round(s / 60);
  if (m < 60) return `about ${m} min left`;
  return `about ${Math.floor(m / 60)} h ${m % 60} min left`;
}

function progressHTML(p) {
  const pct = Math.round((p.fraction || 0) * 100);
  const frames = p.total ? `${p.done || 0} of ${p.total} ${p.unit || 'frames'}` : '';
  return `<div class="progress" id="prog">
    <div class="runbar"><strong id="prog-stage">${esc(p.stage || 'Working')}…</strong><span class="mono small muted" id="prog-txt">${pct}% · ${esc(frames)} ${esc(fmtEta(p.eta_s))}</span></div>
    ${p.remote && p.job !== 'remote' ? `<span class="small muted">On <strong>${esc(p.where || 'the other Mac')}</strong> through the shared folder${p.remote_seen ? ` · last news ${esc(p.remote_seen)}` : ''}. You can close this Mac or quit Mitosight: the other Mac keeps going, and opening this experiment again shows the results.</span>`
      : p.job === 'remote' ? `<span class="small muted">Analysing <strong>${esc(p.experiment || '')}</strong>, sent through the shared folder. The other Mac shows the progress too.</span>`
      : p.workers > 1 ? `<span class="small muted">Using ${p.workers} processor cores. You can switch to other apps; the analysis keeps going and the Dock icon shows the progress.</span>` : ''}
    <div class="bar"><div id="prog-bar" style="width:${pct}%"></div></div>
    <div><button class="btn sm" id="btn-cancel">Cancel</button></div></div>`;
}

function updateProgressUI(p) {
  const bar = document.getElementById('prog-bar');
  if (bar) {
    const pct = Math.round((p.fraction || 0) * 100);
    bar.style.width = pct + '%';
    $('#prog-stage').textContent = (p.stage || 'Working') + '…';
    $('#prog-txt').textContent = `${pct}% · ${p.total ? `${p.done || 0} of ${p.total} ${p.unit || 'frames'}` : ''} ${fmtEta(p.eta_s)}`;
  } else if (p.running && S.view === 'experiment') {
    render();
  }
}

// ---------------------------------------------------------------- step 1: experiment
async function chooseFolder() {
  try {
    let r;
    const shell = window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder;
    if (shell) r = { path: await window.pywebview.api.pick_folder() };
    else r = await api('pick_folder', {});
    if (r.path) await openFolder(r.path);
    else if (!S.st.native_dialogs) { const m = $('#manual'); if (m) m.style.display = 'flex'; }
  } catch (e) { fail(e); }
}

async function openFolder(path) {
  try {
    S.st = await api('open', { path });
    S.v.well = null; S.sc.sel = null; S.sc.cond = null; S.pop.scond = null; S.activeCond = null;
    updateSteps();
    setView('experiment');
    if (S.st.progress && S.st.progress.running) startPolling();
  } catch (e) { fail(e); }
}

function renderWelcome() {
  const st = S.st;
  const p = st.progress || {};
  const recent = (st.recent || []).map((r) => `<button type="button" data-folder="${esc(r.folder)}"><span>${esc(r.name)}<br><span class="small muted mono">${esc(r.folder)}</span></span><span class="small muted">${esc(r.opened || '')}</span></button>`).join('');
  main.innerHTML = `<div class="welcome">
    <div style="display:flex;flex-direction:column;gap:10px"><span class="eyebrow">PIP-FUCCI · Incucyte</span>
      <h1>Analyse a PIP-FUCCI time-lapse experiment</h1>
      <p class="muted" style="font-size:15px">Open the folder you exported from the Incucyte: single-channel TIFF or PNG images for Phase, Green and Red (raw 16-bit TIFFs measure brightness best). Results are saved next to the images, in a folder called “PIP-FUCCI results”.</p></div>
    ${p.running ? `<div class="card">${progressHTML(p)}</div>` : `<div style="display:flex;gap:12px;flex-wrap:wrap">
      <button class="btn primary" id="btn-open">${ICON.folder} Open Incucyte folder…</button>
      <button class="btn" id="btn-demo">Try with demo data</button></div>`}
    <div id="manual" style="display:none;gap:10px;flex-wrap:wrap;align-items:center">
      <input class="input" id="manual-path" placeholder="/Users/you/Incucyte/Export" style="flex:1 1 360px">
      <button class="btn" id="manual-open">Open</button></div>
    ${recent ? `<div class="card tight"><h3>Recent experiments</h3><div class="recent">${recent}</div></div>` : ''}
    <p class="small muted">The demo creates a small synthetic experiment in “${esc(st.demo_folder)}” and analyses it, so you can try every screen.</p>
  </div>`;
  const o = $('#btn-open'); if (o) o.onclick = chooseFolder;
  const d = $('#btn-demo'); if (d) d.onclick = async () => { try { await api('demo', {}); await refreshState(); render(); } catch (e) { fail(e); } };
  const c = $('#btn-cancel'); if (c) c.onclick = () => api('cancel', {}).catch(fail);
  $('#manual-open').onclick = () => openFolder($('#manual-path').value.trim());
  $$('.recent button').forEach((b) => b.onclick = () => openFolder(b.dataset.folder));
}

function runCard(e) {
  const p = S.st.progress || {};
  let body;
  const sm = e.summary;
  const nMovies = Object.values(sm.fields || {}).reduce((a, f) => a + f.length, 0);
  if (p.running) body = progressHTML(p);
  else {
    let msg, btns;
    if (!e.has_results) {
      msg = `<strong>Ready to analyse</strong><span class="muted"> · ${nMovies} movie${nMovies === 1 ? '' : 's'} (well × field), ${sm.n_frames} frames each.</span>`;
      btns = `<button class="btn primary" id="btn-run" ${e.channels_ok ? '' : 'disabled'}>Run analysis ${ICON.arrow}</button>`;
    } else if (e.stale === 'segmentation') {
      msg = `<strong>Settings changed</strong><span class="muted"> · segmentation settings changed since the last run. Re-run to update the results.</span>`;
      btns = `<button class="btn primary" id="btn-run">Re-run analysis</button>`;
    } else if (e.stale === 'tracking') {
      msg = `<strong>Tracking settings changed</strong><span class="muted"> · updating tracks takes seconds; segmentation is kept.</span>`;
      btns = `<button class="btn" id="btn-run">Re-run everything</button><button class="btn primary" id="btn-retrack">Update tracking</button>`;
    } else if (e.track_outdated && !e.old_format) {
      msg = `<strong>Better colourless-cell recognition</strong><span class="muted"> · colourless cells (dashed circles) are now only kept where no nucleus was detected, one per spot, and while phase contrast still shows the cell. Update tracking to apply it: segmentation, gates, plate map and removals are kept.</span>`;
      btns = `<button class="btn" id="btn-next">Look at current results</button><button class="btn primary" id="btn-retrack">Update tracking</button>`;
    } else if (e.old_format) {
      msg = `<strong>Analysed with an earlier version</strong><span class="muted"> · re-run to get background removal, tracking through colourless cells and confluence of all cells. Plate map, gates and settings are kept.</span>`;
      btns = `<button class="btn" id="btn-next">Look at current results</button><button class="btn primary" id="btn-run">Re-run analysis</button>`;
    } else {
      msg = `<strong>Analysed</strong><span class="muted"> · ${esc((e.run || '').replace('T', ' '))} · ${e.n_cells.toLocaleString()} detections in ${e.n_tracks.toLocaleString()} tracks.</span>`;
      btns = `<button class="btn" id="btn-run">Re-run analysis</button><button class="btn primary" id="btn-next">Continue to segmentation ${ICON.arrow}</button>`;
    }
    const rm = e.remote || {};
    if (rm.use) btns = btns.replace(/(Run analysis|Re-run analysis|Re-run everything)/, `$1 on ${esc(rm.target)}`);
    const where = rm.use
      ? `<div class="small" style="margin-top:4px;color:${rm.online ? 'var(--text2)' : '#F7DFA0'}">${rm.online
        ? `Runs on <strong>${esc(rm.target)}</strong> (seen ${esc(rm.seen)}) through the shared folder. This Mac can be closed; the results appear on both Macs.`
        : `<strong>${esc(rm.target)}</strong> was last seen ${esc(rm.seen)}. The analysis starts when it is on with Mitosight open. To analyse here instead, choose This Mac in Settings.`}${rm.older
        ? `<br><span style="color:#F7DFA0">${esc(rm.target)} has an older Mitosight (${esc(rm.version)}). Open Mitosight on it and click Update, so both Macs analyse the same way.</span>` : ''}</div>`
      : rm.why ? `<div class="small muted" style="margin-top:4px">${esc(rm.why)}</div>` : '';
    body = `<div class="runbar"><div>${msg}${where}${e.channels_ok ? '' : `<div class="small" style="color:#F7DFA0;margin-top:4px">${esc(e.channels_msg)}</div>`}</div><div style="display:flex;gap:10px;flex-wrap:wrap">${btns}</div></div>`;
    if (p.stalled) body = stalledHTML(p.stalled) + body;
    else if (p.error) body = `<div class="err">The last run failed: ${esc(p.error)}</div>` + body;
  }
  return `<section class="card" aria-label="Analysis">${body}</section>`;
}

// The other Mac did not start the analysis within 2 minutes (or stopped answering): why, and what now.
function stalledHTML(st) {
  return `<div class="err" style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px">
    <strong>${st.running ? 'Stopped waiting for' : 'Stopped: nothing happened on'} ${esc(st.who)} after ${esc(st.limit || '2 minutes')}.</strong>
    <span>${esc(st.cause)}</span><span><strong>What to do:</strong> ${esc(st.fix)}</span>
    <details><summary class="small">Details</summary><ul class="small" style="margin:6px 0 0;padding-left:18px">${(st.facts || []).map((f) => `<li>${esc(f)}</li>`).join('')}</ul></details>
    <span style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn sm primary" data-stall="here">Analyse on this Mac instead</button>
      <button class="btn sm" data-stall="again">Try ${esc(st.who)} again</button>
      <button class="btn sm" data-stall="copy">Copy diagnostics</button>
      <button class="btn sm" data-stall="email">Email diagnostics to Abed</button></span></div>`;
}

async function diagAction(what) {
  try {
    if (what === 'copy') {
      const d = await api('diagnostics');
      await navigator.clipboard.writeText(d.text);
      toast('Diagnostics copied: paste them into a message to Abed.');
    } else if (what === 'email') {
      const r = await api('send_diagnostics', { how: 'email' });
      toast(`An email is ready to send (the full report is on the Desktop: ${r.saved.split('/').pop()}).`, { ms: 12000 });
    } else if (what === 'save') {
      const r = await api('send_diagnostics', { how: 'save' });
      toast('Saved the diagnostics.', { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.saved }).catch(fail) }, ms: 12000 });
    }
  } catch (err) { fail(err); }
}

function dataCard(e) {
  const sm = e.summary, s = e.settings;
  const fpw = (sm.fields_per_well || []).join(', ') || '–';
  const hours = sm.n_frames > 1 ? (sm.n_frames - 1) * s.interval_min / 60 : 0;
  const issues = (sm.issues || []).map((t) => `<div class="check">${ICON.warn}<span>${esc(t)}</span></div>`).join('');
  const img = sm.image || {};
  const okLines = [];
  const kind = { merged: ', merged colour', tinted: ', each channel in its own colour (read as one channel)' }[img.colour] || ', single channel';
  if (img.width) okLines.push(`${(img.formats || ['TIFF']).join(' and ')}, ${img.width} × ${img.height} px, ${esc(img.dtype === 'uint8' ? '8-bit' : img.dtype === 'uint16' ? '16-bit' : img.dtype)}${kind}`);
  okLines.push('Well, field and timepoint read from file names');
  const opts = (sel) => ['phase', 'green', 'red', 'ignore'].concat(sel === 'rgb' ? ['rgb'] : [])
    .map((o) => `<option value="${o}" ${o === sel ? 'selected' : ''}>${{ phase: 'Phase contrast', green: 'Green (PIP-mVenus)', red: 'Red (mCherry-Geminin)', ignore: 'Ignore', rgb: 'Merged colour' }[o]}</option>`).join('');
  const groups = (sm.groups || []).map((g) => `<div class="setrow" style="padding:8px 0"><div class="lbl"><span class="mono" style="color:var(--text2);font-size:13px">${esc(g.key)}</span><span>${g.count} files</span></div>
    <select class="input chmap" data-key="${esc(g.key)}" aria-label="Channel for ${esc(g.key)}" style="flex:0 0 220px">${opts(s.channel_map[g.key])}</select></div>`).join('');
  return `<section class="card" aria-labelledby="data-h">
    <div class="card-head"><div><h2 id="data-h">Image data</h2><p>Raw single-channel images, not merged colour exports.</p></div>
      <button class="btn" id="btn-reveal">${ICON.folder} Show in Finder</button></div>
    <div class="path">${esc(sm.folder)}</div>
    <div class="stats">
      <div class="stat"><span class="small muted">Wells</span><span class="v">${sm.wells.length}</span></div>
      <div class="stat"><span class="small muted">Fields / well</span><span class="v">${esc(fpw)}</span></div>
      <div class="stat"><span class="small muted">Frames</span><span class="v">${sm.n_frames}</span></div>
      <div class="stat"><span class="small muted">Movie length</span><span class="v">${num(hours)} h</span></div>
    </div>
    <div style="display:flex;flex-direction:column;gap:8px">${issues}${okLines.map((t) => `<div class="check">${ICON.check}<span>${esc(t)}</span></div>`).join('')}</div>
    <div><h3>Channels</h3><p class="small muted" style="margin-top:2px">Files are grouped by folder and name. Check each group is the right channel.</p>${groups}</div>
  </section>`;
}

function plateCard(e) {
  const s = e.settings, sm = e.summary;
  const present = new Set(sm.wells);
  const conds = s.conditions || [];
  if (!S.activeCond || (S.activeCond !== '_exclude' && !conds.find((c) => c.id === S.activeCond))) S.activeCond = conds.length ? conds[0].id : null;
  const byId = Object.fromEntries(conds.map((c) => [c.id, c]));
  const exList = s.excluded || [];
  const exWell = new Set([...exList.filter((x) => !x.includes('_')), ...(e.excluded_wells || [])]);
  const exField = new Set(exList.filter((x) => x.includes('_')).map((x) => x.split('_')[0]));
  const rows = 'ABCDEFGH'.split('').map((r) => {
    const cells = Array.from({ length: 12 }, (_, i) => {
      const w = r + (i + 1);
      const isPar = s.parental_well === w;
      const c = byId[s.wells[w]];
      const col = isPar ? '#A0A8B2' : c ? c.color : null;
      const exNote = exWell.has(w) ? ', excluded from results (blurry)' : exField.has(w) ? ', some fields excluded' : '';
      const label = `Well ${w}` + (present.has(w) ? (isPar ? ', parental control' : c ? ', ' + c.name : ', not assigned') : ', no images') + exNote;
      return `<button type="button" class="well${exWell.has(w) ? ' excluded' : ''}" data-well="${w}" ${present.has(w) ? '' : 'disabled'} title="${esc(label)}" aria-label="${esc(label)}"
        style="${col ? `background:${col};border-color:${col}` : present.has(w) ? 'border-color:#6B7480' : ''}${isPar ? ';background-image:repeating-linear-gradient(45deg,#0F1215 0 3px,transparent 3px 6px)' : ''}"></button>`;
    }).join('');
    return `<div class="prow"><span class="hdr">${r}</span>${cells}</div>`;
  }).join('');
  const counts = {};
  Object.entries(s.wells).forEach(([w, c]) => { if (present.has(w)) counts[c] = (counts[c] || 0) + 1; });
  const condRows = conds.map((c) => `<div class="cond">
      <button type="button" class="chip cond-pick" data-id="${c.id}" aria-pressed="${c.id === S.activeCond}" title="Paint wells with this condition"><span class="dot" style="background:${c.color}"></span><span class="mono small muted">${counts[c.id] || 0}</span></button>
      <input type="text" class="input cond-name" data-id="${c.id}" value="${esc(c.name)}" aria-label="Condition name">
      <input type="color" class="cond-color" data-id="${c.id}" value="${c.color}" aria-label="Condition colour">
      <button type="button" class="btn sm cond-del" data-id="${c.id}" aria-label="Remove ${esc(c.name)}">${ICON.x}</button></div>`).join('');
  const parOpts = ['<option value="">None</option>'].concat(sm.wells.map((w) => `<option value="${w}" ${s.parental_well === w ? 'selected' : ''}>${w}</option>`)).join('');
  return `<section class="card" aria-labelledby="plate-h">
    <div class="card-head"><div><h2 id="plate-h">Plate map</h2><p>Pick a condition, then click wells to assign or clear them. Statistics are done per well.</p></div></div>
    <div style="overflow-x:auto"><div class="plate"><div class="prow"><span></span>${Array.from({ length: 12 }, (_, i) => `<span class="hdr">${i + 1}</span>`).join('')}</div>${rows}</div></div>
    <div class="cond-list">${condRows}<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><button type="button" class="btn ghost sm" id="cond-add">${ICON.plus} Condition</button>
      <button type="button" class="chip cond-pick" data-id="_exclude" aria-pressed="${S.activeCond === '_exclude'}" title="Click wells to leave them out of every result (blurry images); click again to include them"><span class="dot" style="background:none;border:2px solid #FF6B6B"></span>Exclude wells (blurry)<span class="mono small muted">${exWell.size}</span></button></div>
      ${S.activeCond === '_exclude' ? '<p class="small muted">Click wells to leave them out of all results (crossed out); click again to bring them back. Nothing is re-analysed. To leave out a single field, use “Use in results” in step 2.</p>' : ''}</div>
    <div class="setrow"><div class="lbl"><label for="parental">Parental (non-FUCCI) control</label><span>Optional. Sets the autofluorescence floor for the gates.</span></div>
      <select id="parental" class="input" style="flex:0 0 160px">${parOpts}</select></div>
  </section>`;
}

function setRow(id, label, hint, value, unit, step, derived, placeholder = '') {
  return `<div class="setrow"><div class="lbl"><label for="${id}">${label}</label><span>${hint}</span></div>
    <div class="unit-input"><input id="${id}" type="number" min="0" step="${step}" value="${esc(value)}" placeholder="${esc(placeholder)}" data-field="${id}"><span>${unit}</span></div>
    <div class="der">${derived}</div></div>`;
}

// The three analysis steps that have an AI alternative: she picks, with one line on each choice.
const METHODS = [
  ['method', 'Nuclei (green and red)', [
    ['classic', 'Built-in', 'Fast and tuned for PIP-FUCCI. Nuclei that touch in dense colonies can be merged into one.'],
    ['cellpose', 'Cellpose-SAM', 'AI that separates touching nuclei better. Slow: SPEED; a stopped run picks up where it was.']]],
  ['cells_method', 'Cells in phase contrast', [
    ['classic', 'Built-in', 'Turns the phase image into a covered area (confluence). It does not tell single cells apart.'],
    ['cellpose', 'Cellpose-SAM', 'AI that outlines every cell, with or without a reporter: confluence from real cells, and a count of cells that have no colour at all. Slow: SPEED.']]],
  ['track_method', 'Tracking', [
    ['classic', 'Built-in', 'Follows cells using the PIP-FUCCI colours and calls divisions from them. Fast.'],
    ['trackastra', 'Trackastra', 'AI trained on many live-cell movies follows the cells; a division counts when the colours agree. About a minute more per field.']]],
];
const AI_VALUES = new Set(['cellpose', 'trackastra']);

function methodsCard(e) {
  const s = e.settings;
  const ad = S.st.addons || {}, vis = ((ad.addons || {}).vision) || {};
  const p = S.st.progress || {};
  const installing = p.running && p.job === 'addon';
  const wantsAI = METHODS.some(([f]) => AI_VALUES.has(s[f]));
  // Cellpose-SAM speed: measured on this Mac when the add-on was installed (a 512 x 512 image), scaled to an
  // Incucyte image (1408 x 1040, about 5.6 times the area); before that, the range seen on Apple silicon.
  const bench = vis.info && vis.info.bench_s_512;
  const speed = bench ? `about ${Math.max(1, Math.round(bench * 5.6))} s per Incucyte image on this Mac (measured), so a big plate can take a night`
    : 'roughly 10–40 s per Incucyte image on Apple silicon, so a big plate can take a night';
  const rows = METHODS.map(([field, label, opts]) => `<div class="mrow"><div class="mlabel">${esc(label)}</div><div class="choices" role="radiogroup" aria-label="${esc(label)}">${opts.map(([v, name, line0]) => {
    const line = line0.replace('SPEED', speed);
    const ai = AI_VALUES.has(v);
    const off = ai && !ad.supported;
    return `<button type="button" class="choice" role="radio" data-method="${field}" data-v="${v}" aria-pressed="${s[field] === v}" aria-checked="${s[field] === v}" ${off ? `disabled title="${esc(ad.why || '')}"` : ''}><span class="cname">${esc(name)}${ai ? ' <span class="aitag">AI</span>' : ''}</span><span class="cline">${esc(line)}</span></button>`;
  }).join('')}</div></div>`).join('');
  let note = '';
  if (!ad.supported) note = `<div class="info">${ICON.info}<span>${esc(ad.why || 'AI add-ons are not available on this Mac.')}</span></div>`;
  else if (installing) note = `<div class="info">${ICON.info}<span>Installing the Image AI add-on: ${esc(p.stage || '')} ${Math.round((p.fraction || 0) * 100)}%. You can keep working.</span></div>`;
  else if (!vis.installed) note = `<div class="info">${ICON.info}<span>The AI choices use the <strong>Image AI add-on</strong> (Cellpose-SAM and Trackastra, ${esc(vis.download || 'about 2.5 GB')}, downloaded once and kept on this Mac). ${S.st.remote_worker ? '' : 'If the Mac mini runs your analyses, install it there too. '}${wantsAI ? '<strong>Needed before the next analysis.</strong>' : ''}</span><button class="btn sm ${wantsAI ? 'primary' : ''}" id="ai-install">Install the Image AI add-on</button></div>`;
  else note = `<p class="small muted" style="margin:0">Image AI add-on installed${vis.info && vis.info.device ? ` (runs on ${vis.info.device === 'mps' ? 'the Mac’s graphics chip' : esc(vis.info.device)})` : ''}. Changing a choice marks the results out of date; nothing re-runs until you start it.</p>`;
  return `<section class="card" aria-labelledby="meth-h"><div class="card-head"><div><h2 id="meth-h">Analysis methods</h2><p>Built-in methods are fast and made for PIP-FUCCI. The AI methods can do better on dense or unusual images but take longer.</p></div></div>
    <div class="methods">${rows}</div>${note}</section>`;
}

async function installAddon(id) {
  try { await api('addon_install', { addon: id }); startPolling(); await refreshState(); render(); } catch (err) { fail(err); }
}

function settingsCard(e) {
  const s = e.settings, d = e.derived;
  const warns = (d.warnings || []).map((w) => `<div class="check">${ICON.warn}<span>${esc(w)}</span></div>`).join('');
  const sens = Math.round(s.sensitivity * 100);
  return `<section class="card" aria-labelledby="acq-h" style="gap:0">
    <div class="card-head" style="padding-bottom:16px"><div><h2 id="acq-h">Acquisition settings</h2><p>Entered per experiment, never hard-coded. Every time and distance parameter below is derived from them, and all axes are in hours.</p></div><span class="small muted">Derived for this experiment</span></div>
    ${setRow('interval_min', 'Frame interval', 'Link distance, gap closing, smoothing, division logic', s.interval_min, 'min', 1, `1 h smoothing = ${d.smoothing_frames} frame${d.smoothing_frames === 1 ? '' : 's'} · durations ± ${num(s.interval_min)} min`)}
    ${setRow('pixel_um', 'Pixel size', '0.62 µm/px is the Incucyte at 20X', s.pixel_um, 'µm/px', 0.01, `1 µm = ${num(1 / s.pixel_um, 2)} px`)}
    ${setRow('nucleus_um', 'Typical nucleus diameter', 'Segmentation diameter', s.nucleus_um, 'µm', 0.5, `${num(d.nucleus_px)} px across`)}
    ${setRow('min_object_um2', 'Smallest object counted as a cell', 'Confluence and colonies: anything smaller in the phase-contrast mask is treated as debris and ignored. Changing it only re-measures, it does not re-run the analysis.', s.min_object_um2, 'µm²', 10, `≈ ${num(d.min_object_diam_um)} µm across · ${d.min_object_px} px`)}
    ${setRow('bg_radius_um', 'Background removal size', 'Green and red haze broader than this (autofluorescence, uneven medium) is subtracted before nuclei are found: a top-hat filter. Empty = one nucleus diameter.', s.bg_radius_um == null ? '' : s.bg_radius_um, 'µm', 1, `${num(d.bg_radius_um)} µm = ${num(d.bg_radius_px)} px${s.bg_radius_um == null ? ' (automatic)' : ''}`, 'auto')}
    ${setRow('max_speed_um_h', 'Max cell speed', 'Search radius = speed × interval ÷ pixel size', s.max_speed_um_h, 'µm/h', 1, `${num(d.search_radius_px)} px search radius per frame`)}
    ${setRow('max_gap_h', 'Max gap', 'Joins a track across frames where the cell was missed', s.max_gap_h, 'h', 0.5, `Closes gaps of up to ${d.max_gap_frames} frame${d.max_gap_frames === 1 ? '' : 's'}`)}
    ${setRow('colourless_h', 'Follow colourless cells for up to', 'Right after division neither reporter is on. Cells are followed through that stretch on phase contrast, for up to this long.', s.colourless_h, 'h', 1, `${d.colourless_frames} frames · shown grey as “Colourless”`)}
    ${setRow('smoothing_h', 'Phase smoothing window', 'Averages phase evidence over this time', s.smoothing_h, 'h', 0.5, `${d.smoothing_frames} frame${d.smoothing_frames === 1 ? '' : 's'}`)}
    <div class="setrow"><div class="lbl"><span class="name">Segmentation</span><span>Built-in nuclear segmentation on red + green (choose Cellpose-SAM under Analysis methods).</span></div>
      <div class="range-row" style="flex:1 1 300px"><label for="sensitivity"><span>Sensitivity to dim cells</span><span class="mono muted">${sens}%</span></label>
        <input type="range" id="sensitivity" min="0" max="100" step="5" value="${sens}"><span class="small muted">Higher keeps dim cells at the G1/S and S/G2 transitions; too high picks up background.</span></div></div>
    <div class="info" style="margin:6px 0 12px">${ICON.info}<span><strong>Division detection: </strong>${esc(d.division_rule)}</span></div>
    ${warns ? `<div class="warn" style="margin-bottom:14px">${warns}</div>` : ''}
  </section>`;
}

function renderExperiment() {
  const e = S.st.experiment;
  if (!e) return renderWelcome();
  const s = e.settings;
  main.innerHTML = header(1, 'Experiment setup', `<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
      <div style="display:flex;flex-direction:column;gap:6px;min-width:280px"><label for="exp-name" class="small muted">Experiment name</label><input id="exp-name" class="input" value="${esc(s.experiment_name)}"></div>
      <button class="btn" id="btn-other">${ICON.folder} Open another folder…</button></div>`)
    + runCard(e) + `<div class="grid2">${dataCard(e)}${plateCard(e)}</div>` + methodsCard(e) + settingsCard(e)
    + `<p class="small muted">Settings, software versions and thresholds are saved with every output, so any figure can be traced back to how it was made.</p>`;

  const save = async (patch) => {
    try {
      const r = await api('settings', patch); S.st = r.state; markSaved(); render();
      if (r.result && r.result.action === 'remeasure') startPolling();
    } catch (err) { fail(err); }
  };
  $('#exp-name').onchange = (ev) => save({ experiment_name: ev.target.value });
  $$('[data-method]').forEach((b) => b.onclick = () => {
    if (b.disabled || b.getAttribute('aria-pressed') === 'true') return;
    save({ [b.dataset.method]: b.dataset.v });
  });
  const ai = $('#ai-install'); if (ai) ai.onclick = () => installAddon('vision');
  $('#btn-other').onclick = chooseFolder;
  $('#btn-reveal').onclick = () => api('reveal', { path: e.summary.folder }).catch(fail);
  const run = $('#btn-run'); if (run) run.onclick = async () => { try { await api('run', {}); await refreshState(); render(); } catch (err) { fail(err); } };
  $$('[data-stall]').forEach((b) => b.onclick = async () => {
    const w = b.dataset.stall;
    if (w === 'here' || w === 'again') {
      try { await api('rerun_stalled', { here: w === 'here' }); await refreshState(); render(); } catch (err) { fail(err); }
    } else diagAction(w);
  });
  const rt = $('#btn-retrack'); if (rt) rt.onclick = async () => { try { await api('retrack', {}); await refreshState(); render(); } catch (err) { fail(err); } };
  const nx = $('#btn-next'); if (nx) nx.onclick = () => setView('viewer');
  const cc = $('#btn-cancel'); if (cc) cc.onclick = () => api('cancel', {}).catch(fail);
  $$('.chmap').forEach((sel) => sel.onchange = () => save({ channel_map: { ...s.channel_map, [sel.dataset.key]: sel.value } }));
  $$('input[data-field]').forEach((inp) => inp.onchange = () => save({ [inp.dataset.field]: inp.value === '' ? null : parseFloat(inp.value) }));
  const sens = $('#sensitivity');
  sens.oninput = () => { sens.parentElement.querySelector('.mono').textContent = sens.value + '%'; };
  sens.onchange = () => save({ sensitivity: parseInt(sens.value, 10) / 100 });
  const m = $('#method'); if (m) m.onchange = () => save({ method: m.value });
  $('#parental').onchange = (ev) => save({ parental_well: ev.target.value || null });
  $$('.well').forEach((b) => b.onclick = () => {
    const w = b.dataset.well;
    if (S.activeCond === '_exclude') {
      const ex = (s.excluded || []).filter((x) => x !== w && !x.startsWith(w + '_'));
      if (!(s.excluded || []).includes(w)) ex.push(w);
      return save({ excluded: ex });
    }
    const wells = { ...s.wells };
    if (!S.activeCond) return toast('Add a condition first.');
    if (wells[w] === S.activeCond) delete wells[w]; else wells[w] = S.activeCond;
    save({ wells });
  });
  $$('.cond-pick').forEach((b) => b.onclick = () => { S.activeCond = b.dataset.id; render(); });
  const conds = () => s.conditions.map((c) => ({ ...c }));
  $$('.cond-name').forEach((inp) => inp.onchange = () => save({ conditions: conds().map((c) => c.id === inp.dataset.id ? { ...c, name: inp.value || c.name } : c) }));
  $$('.cond-color').forEach((inp) => inp.onchange = () => save({ conditions: conds().map((c) => c.id === inp.dataset.id ? { ...c, color: inp.value } : c) }));
  $$('.cond-del').forEach((b) => b.onclick = () => {
    const id = b.dataset.id;
    const wells = Object.fromEntries(Object.entries(s.wells).filter(([, c]) => c !== id));
    save({ conditions: conds().filter((c) => c.id !== id), wells });
  });
  $('#cond-add').onclick = () => {
    const cs = conds();
    let n = cs.length + 1;
    while (cs.find((c) => c.id === 'c' + n)) n++;
    cs.push({ id: 'c' + n, name: 'Condition ' + n, color: COLORS[(n - 1) % COLORS.length] });
    S.activeCond = 'c' + n;
    save({ conditions: cs });
  };
}

// ---------------------------------------------------------------- step 2: viewer + gates
function stopPlay() {
  S.v.playing = false;
  if (S.v.timer) { clearTimeout(S.v.timer); S.v.timer = null; }
}

const NAV_ICON = {
  first: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 5v14M18 6l-7 6 7 6"></path></svg>',
  prev: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"></path></svg>',
  next: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"></path></svg>',
  last: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 5v14M6 6l7 6-7 6"></path></svg>',
};

function condOfWell(w) {
  const s = S.st.experiment.settings;
  const c = s.conditions.find((x) => x.id === s.wells[w]);
  return w === s.parental_well ? 'Parental' : c ? c.name : 'Unassigned';
}

function renderViewer() {
  const e = S.st.experiment;
  if (!hasResults()) return needResults();
  const movies = e.movies;
  if (!S.v.well || !movies.find((m) => m.well === S.v.well && m.field === S.v.field)) { S.v.well = movies[0].well; S.v.field = movies[0].field; }
  const nF = e.hours.length;
  S.v.frame = clamp(S.v.frame, 0, nF - 1);
  const s = e.settings;
  const mv = movies.find((m) => m.well === S.v.well && m.field === S.v.field);
  const shape = mv.shape || [1040, 1408];
  S.v.shape = shape;
  const scalePct = (50 / s.pixel_um) / shape[1] * 100;
  // the time label keeps one width (its longest text), so the time bar beside it never moves
  const hEnd = num(e.hours[nF - 1]);
  const tChars = Math.max(...e.hours.map((h) => `${num(h)} h / ${hEnd} h`.length));
  const fChars = `frame ${nF} of ${nF}`.length;
  const tlabW = `max(${tChars + 1}ch * 14 / 12, ${fChars + 1}ch)`;
  const opts = movies.map((m) => `<option value="${m.well}|${m.field}" ${m.well === S.v.well && m.field === S.v.field ? 'selected' : ''}>${movieLabel(m)}</option>`).join('');
  const layerDefs = [['phase', 'Phase contrast', '#8A929B'], ['green', 'PIP-mVenus', '#3FBF6A'], ['red', 'mCherry-Geminin', '#E5486E'],
    ['bgsub', 'Remove background', '#9CC2FF'], ['masks', 'Nucleus outlines', '#E7E9EC'], ['cl', 'Colourless cells', '#B4BAC2'], ['ids', 'Cell numbers', '#F2C94C'], ['confluence', 'Confluence area', '#5AB8FF']];
  const layers = layerDefs.map(([k, n, c]) => `<label class="chip" title="${k === 'bgsub' ? 'Show red and green with the autofluorescent background subtracted, as the analysis sees them' : k === 'confluence' ? 'Area counted as covered by cells (from phase contrast, all cells whatever their colour)' : k === 'cl' ? 'Dashed grey circles: cells that had a green or red nucleus earlier, lost both colours, and are still followed on phase contrast (up to ' + num(s.colourless_h) + ' h). Not counted in Nuclei here or the phase gates.' : ''}"><input type="checkbox" data-layer="${k}" ${(k === 'ids' ? S.v.ids : S.v.layers.has(k)) ? 'checked' : ''}><span class="dot" style="background:${c};border-radius:3px"></span>${n}</label>`).join('');
  main.innerHTML = header(2, 'Segment &amp; gate', `<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      <span class="mono small" style="padding:6px 10px;border-radius:6px;background:var(--panel2);color:var(--text2)">${num(s.interval_min)} min · ${num(s.pixel_um, 3)} µm/px</span>
      <select class="input" id="movie" aria-label="Well and field">${opts}</select></div>`)
    + `<div class="row-wrap">
      <section class="card tight" style="flex:3 1 560px" aria-label="Image viewer">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
          <div class="legend" role="group" aria-label="Layers">${layers}<select class="input" id="ow" aria-label="Outline thickness" title="How thick the nucleus outlines are drawn" style="height:32px;font-size:12px;padding:0 8px">${[[1, 'Thin outlines'], [2, 'Medium outlines'], [3, 'Thick outlines']].map(([v, n]) => `<option value="${v}" ${S.v.ow === v ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><span class="small muted">Use in results</span>
            <div class="seg" role="group" aria-label="Use this image in results" title="Leave out blurry images. Nothing is re-analysed; they are just left out of the results, figures and exports.">
              <button type="button" data-useres="yes">Yes</button><button type="button" data-useres="image" title="Only this image: this field at this time point (key X)">Not this image</button><button type="button" data-useres="field" title="This field at every time point">Not this field</button><button type="button" data-useres="well" title="Every field of the well, at every time point">Not well ${esc(S.v.well)}</button></div>
            <button type="button" class="btn sm" id="exp-toggle" style="margin-left:auto" aria-expanded="${S.v.expOpen ? 'true' : 'false'}" aria-controls="exp-panel" title="Save this image with its outlines, numbers and confluence at full resolution, for a paper or a talk">${ICON.download || ''} Export image</button></div></div>
        <div class="viewer-wrap" id="vwrap" style="aspect-ratio:${shape[1]} / ${shape[0]}">
          <img id="frame-img" alt="Field of view with segmented nuclei">
          <svg class="ids-layer" id="ids" viewBox="0 0 ${shape[1]} ${shape[0]}" preserveAspectRatio="none" aria-label="Cell numbers"></svg>
          <div class="ov" style="left:12px;top:12px;pointer-events:none" id="ov-time">t = 0 h</div>
          <div class="ov" style="right:12px;top:12px;pointer-events:none">${S.v.well} · field ${S.v.field}</div>
          <div class="ex-flag" id="ex-flag" hidden></div>
          <div class="scale" style="width:${scalePct}%;pointer-events:none"><div></div><span>50 µm</span></div>
        </div>
        <div class="frame-nav" role="group" aria-label="Frame">
          <button class="btn" id="f-first" aria-label="First frame" title="First frame">${NAV_ICON.first}</button>
          <button class="btn" id="f-b5" aria-label="Back 5 frames" title="Back 5 frames">−5</button>
          <button class="btn" id="f-prev" aria-label="Previous frame" title="Previous frame (←)">${NAV_ICON.prev}</button>
          <button class="play" id="play" aria-label="Play" title="Play / pause (Space)">${ICON.play}</button>
          <button class="btn" id="f-next" aria-label="Next frame" title="Next frame (→)">${NAV_ICON.next}</button>
          <button class="btn" id="f-f5" aria-label="Forward 5 frames" title="Forward 5 frames">+5</button>
          <button class="btn" id="f-last" aria-label="Last frame" title="Last frame">${NAV_ICON.last}</button>
          <span style="display:inline-flex;align-items:center;gap:6px;margin-left:8px" class="small muted"><label for="f-num">Frame</label><input type="number" id="f-num" min="1" max="${nF}" value="${S.v.frame + 1}"> of ${nF}</span>
          <select class="input" id="fps" aria-label="Playback speed" style="height:40px;margin-left:auto">${[2, 4, 6, 10].map((v) => `<option value="${v}" ${S.v.fps === v ? 'selected' : ''}>${v} frames/s</option>`).join('')}</select>
        </div>
        <div class="scrub">
          <div style="flex:1 1 240px;min-width:0;display:flex;flex-direction:column;gap:4px"><input type="range" id="scrub" min="0" max="${nF - 1}" step="1" value="${S.v.frame}" aria-label="Time" style="width:100%;flex:none">
            <div class="ex-ticks" id="ex-ticks" aria-hidden="true"></div></div>
          <div style="display:flex;flex-direction:column;align-items:flex-end;font-family:var(--mono);font-size:12px;color:var(--text2);flex:none;width:${tlabW}">
            <span style="font-size:14px;color:var(--text);white-space:nowrap" id="t-label"></span><span style="white-space:nowrap" id="f-label"></span></div>
        </div>
        <div id="exp-panel" class="exp-panel" ${S.v.expOpen ? '' : 'hidden'}></div>
        <div class="ex-list" id="ex-list"></div>
        <div id="rm-list"></div>
        <div id="sel-info"></div>
        <p class="small muted"><span class="kbd">←</span> <span class="kbd">→</span> one frame · <span class="kbd">Shift</span> + arrow five frames · <span class="kbd">Space</span> play or pause · <span class="kbd">X</span> leave this image out (or bring it back) · click a cell to select it and follow it through the movie · <span class="kbd">Delete</span> removes the selected object from the counts (debris, a bright spot) · with <em>Confluence area</em> on, click a blue area to stop counting it.</p>
      </section>
      <div style="flex:2 1 340px;min-width:0;display:flex;flex-direction:column;gap:22px">
        <section class="card tight" aria-labelledby="gate-h">
          <div class="card-head"><div><h2 id="gate-h">Phase gates</h2><p id="gate-p">Red vs green for every nucleus in this field at <span id="gate-t">0</span> h.</p></div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;justify-content:flex-end">
              <div class="seg" role="group" aria-label="How phases are called"><button type="button" data-gm="clusters" title="Machine learning: a Gaussian mixture model finds the G1, S, G2/M and dim groups in all the nuclei of the experiment; each nucleus gets its most likely group">Clusters</button><button type="button" data-gm="lines" title="Two gate lines you set by hand">Lines</button></div>
              <button class="btn sm" id="auto-gates">Auto</button><button class="btn sm" id="refit" hidden title="Fit the groups again to the nuclei as they are now">Fit again</button></div></div>
          <canvas id="scatter" style="width:100%;aspect-ratio:1.07;border-radius:8px;background:#0F1215;touch-action:none" role="img" aria-label="Scatter of green versus red with gates"></canvas>
          <div class="small muted" id="gm-info" hidden></div>
          <div id="gate-sliders" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:12px">
            <div class="range-row"><label for="gg"><span>Green gate</span><span class="mono muted" id="gg-l"></span></label><input type="range" id="gg" min="0.02" max="1.2" step="0.005"></div>
            <div class="range-row"><label for="gr"><span>Red gate</span><span class="mono muted" id="gr-l"></span></label><input type="range" id="gr" min="0.02" max="1.2" step="0.005"></div>
          </div>
          <div class="stack" id="stack"></div>
          <div class="classes" id="classes"></div>
        </section>
        <section class="card tight" aria-labelledby="det-h">
          <h2 id="det-h">Detection</h2>
          <div class="stats"><div class="stat"><span class="small muted">Nuclei here</span><span class="v" id="st-det">–</span></div>
            <button type="button" class="stat stat-btn" id="st-cl-btn" title="Cells that had a green or red nucleus earlier and lost both colours; phase contrast still shows a cell there, so they are followed (up to ${num(s.colourless_h)} h). Not counted in Nuclei here or the phase gates. Click to show them as dashed grey circles."><span class="small muted">Colourless</span><span class="v" id="st-cl">–</span></button>
            <div class="stat" title="Area covered by all cells, from phase contrast"><span class="small muted">Confluence</span><span class="v" id="st-conf">–</span></div>
            <div class="stat" title="Separate objects in the confluence mask (touching cells form one colony)"><span class="small muted">Colonies</span><span class="v" id="st-col">–</span></div>
            <div class="stat"><span class="small muted">Mean colony area</span><span class="v" id="st-cola" style="font-size:18px">–</span></div>
            <div class="stat" id="st-pc-box" hidden title="Cells outlined in phase contrast by Cellpose-SAM, with or without a reporter. ‘No colour’: cells with no green or red nucleus inside, such as cells that do not carry the reporter."><span class="small muted">Cells (phase) · no colour</span><span class="v" id="st-pc">–</span></div>
            <div class="stat"><span class="small muted">Tracks (all)</span><span class="v">${e.n_tracks.toLocaleString()}</span></div></div>
          <div style="border-top:1px solid #23282D;padding-top:12px;display:flex;flex-direction:column;gap:10px">
            <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px"><strong style="font-size:14px">Confluence mask</strong><span class="small muted">changes show on the image at once</span></div>
            <div class="range-row"><label for="v-csens"><span>Sensitivity</span><span class="mono muted" id="v-csens-l">${num(s.conf_sensitivity, 2)}</span></label>
              <input type="range" id="v-csens" min="0" max="1" step="0.05" value="${s.conf_sensitivity}" aria-describedby="v-csens-h"><span class="small muted" id="v-csens-h">Higher picks up flatter, fainter cells; lower keeps only clearly textured cells (less background).</span></div>
            <div class="setrow"><div class="lbl"><label for="v-cbridge">Join gaps up to</label><span>Fills the flat space between neighbouring cells so a colony is one area. Empty = half a nucleus.</span></div>
              <div class="unit-input" style="flex:0 0 140px"><input id="v-cbridge" type="number" min="0" max="100" step="1" placeholder="${num(e.derived.conf_bridge_um)}" value="${s.conf_bridge_um == null ? '' : esc(s.conf_bridge_um)}"><span>µm</span></div></div>
            <div class="setrow"><div class="lbl"><label for="v-cadj">Grow / shrink edge</label><span>Positive grows the outline outward, negative pulls it in.</span></div>
              <div class="unit-input" style="flex:0 0 140px"><input id="v-cadj" type="number" min="-20" max="20" step="0.5" value="${esc(s.conf_adjust_um)}"><span>µm</span></div></div>
            <div id="v-cstale"></div>
          </div>
          <div class="setrow"><div class="lbl"><label for="v-minobj">Smallest object counted</label><span>Smaller specks in the confluence mask are debris: drawn with an <span style="color:#FF8C26">orange outline</span> and left out of confluence and colonies.</span></div>
            <div class="unit-input" style="flex:0 0 140px"><input id="v-minobj" type="number" min="0" step="10" value="${esc(s.min_object_um2)}"><span>µm²</span></div></div>
          <p class="small muted">Confluence is the area covered by every cell in phase contrast, coloured or not; turn on “Confluence area” to see it. <strong>Nuclei here</strong> counts green or red nuclei. <strong>Colourless</strong> are cells whose nucleus was green or red earlier and has gone dark (just after division, or losing the reporter); phase contrast still shows a cell where it was last seen, so it is followed for up to ${num(s.colourless_h)} h. They are drawn as dashed grey circles (“Colourless cells”) and left out of Nuclei here and the phase gates. Cells that never had a coloured nucleus are only in confluence.</p>
          <div><div class="kv"><span class="muted">Method</span><span>${s.method === 'cellpose' ? 'Cellpose' : 'Built-in'} on red + green</span></div>
          <div class="kv"><span class="muted">Background</span><span class="mono">top-hat, ${num(e.derived.bg_radius_um)} µm</span></div>
          <div class="kv"><span class="muted">Diameter</span><span class="mono">${num(e.derived.nucleus_px)} px (${num(s.nucleus_um)} µm)</span></div>
          <div class="kv"><span class="muted">Registration</span><span>Phase contrast, per field</span></div></div>
        </section>
        <section class="card tight" aria-labelledby="chk-h">
          <h2 id="chk-h">Checks</h2>
          <div id="chk-blur"><p class="small muted">Looking for blurry images…</p></div>
          <div id="chk-debris" style="border-top:1px solid #23282D;padding-top:12px"></div>
        </section>
        <div style="display:flex;justify-content:flex-end;gap:10px;flex-wrap:wrap">
          <button class="btn primary" id="to-pop">Population results ${ICON.arrow}</button></div>
      </div></div>`;

  $$('[data-useres]').forEach((b) => b.onclick = () => setUseRes(b.dataset.useres));
  loadChecks();
  $('#exp-toggle').onclick = () => { S.v.expOpen = !S.v.expOpen; $('#exp-toggle').setAttribute('aria-expanded', S.v.expOpen ? 'true' : 'false'); renderExportPanel(); };
  renderExportPanel();
  $('#movie').onchange = (ev) => { const [w, f] = ev.target.value.split('|'); S.v.well = w; S.v.field = parseInt(f, 10); S.v.sel = null; S.v.spot = null; stopPlay(); renderViewer(); };
  $$('input[data-layer]').forEach((c) => c.onchange = () => {
    const k = c.dataset.layer;
    if (k === 'ids') { S.v.ids = c.checked; drawIds(); if (c.checked) loadCells(); return; }
    if (k === 'cl') { if (c.checked) S.v.layers.add(k); else S.v.layers.delete(k); drawIds(); if (c.checked) loadCells(); return; }
    if (c.checked) S.v.layers.add(k); else S.v.layers.delete(k);
    loadFrame();
  });
  $('#st-cl-btn').onclick = () => {  // show where the colourless cells are, and make them blink for a moment
    S.v.layers.add('cl'); const cb = $('input[data-layer=cl]'); if (cb) cb.checked = true;
    const svg = $('#ids'); if (svg) { svg.classList.remove('cl-flash'); void svg.offsetWidth; svg.classList.add('cl-flash'); }
    loadCells();
  };
  $('#ow').onchange = (ev) => { S.v.ow = +ev.target.value; try { localStorage.setItem('mitosight.ow', String(S.v.ow)); } catch (e) { /* private window */ } prefetched.clear(); loadFrame(); };
  const scrub = $('#scrub');
  scrub.oninput = () => goFrame(parseInt(scrub.value, 10));
  $('#f-num').onchange = (ev) => goFrame((parseInt(ev.target.value, 10) || 1) - 1);
  $('#f-first').onclick = () => goFrame(0);
  $('#f-last').onclick = () => goFrame(nF - 1);
  $('#f-prev').onclick = () => goFrame(S.v.frame - 1);
  $('#f-next').onclick = () => goFrame(S.v.frame + 1);
  $('#f-b5').onclick = () => goFrame(S.v.frame - 5);
  $('#f-f5').onclick = () => goFrame(S.v.frame + 5);
  $('#fps').onchange = (ev) => { S.v.fps = parseInt(ev.target.value, 10); };
  $('#play').onclick = togglePlay;
  $('#to-pop').onclick = () => setView('population');
  $('#auto-gates').onclick = async () => { try { await api('gates', { auto: true }); S.v.ver++; markSaved(); await refreshState(); loadScatter(); loadFrame(); } catch (err) { fail(err); } };
  const gating = async (body) => {
    try {
      const r = await api('gates', body);
      if (body.mode && r.mode !== body.mode) toast(`Could not use clusters here: ${r.note || 'the groups did not separate'}. The gate lines are used instead.`, { bad: true });
      S.v.ver++; markSaved(); await refreshState(); loadScatter(); loadFrame();
    } catch (err) { fail(err); }
  };
  $$('[data-gm]').forEach((b) => b.onclick = () => gating({ mode: b.dataset.gm }));
  $('#refit').onclick = () => gating({ refit: true });
  const img = $('#frame-img');
  img.onload = () => { if (S.v.playing) S.v.timer = setTimeout(advance, Math.max(0, 1000 / S.v.fps - (performance.now() - S.v.t0))); };
  img.onerror = () => { if (S.v.playing) S.v.timer = setTimeout(advance, 300); };
  $('#ids').onclick = pickCell;
  $('#v-minobj').onchange = async (ev) => {
    const v = parseFloat(ev.target.value);
    if (!isFinite(v) || v < 0) return;
    try {
      const r = await api('settings', { min_object_um2: v });
      S.st = r.state; markSaved();
      if (!S.v.layers.has('confluence')) { S.v.layers.add('confluence'); const c = $('input[data-layer=confluence]'); if (c) c.checked = true; }
      S.v.ver++; loadFrame();
      if (r.result.action === 'remeasure') startPolling();
    } catch (err) { fail(err); }
  };
  const confSave = async (patch) => {
    try {
      const r = await api('settings', patch);
      S.st = r.state; markSaved();
      if (!S.v.layers.has('confluence')) { S.v.layers.add('confluence'); const c = $('input[data-layer=confluence]'); if (c) c.checked = true; }
      S.v.ver++; loadFrame(); confStale();
    } catch (err) { fail(err); }
  };
  const cs = $('#v-csens');
  cs.oninput = () => { $('#v-csens-l').textContent = num(+cs.value, 2); };
  cs.onchange = () => confSave({ conf_sensitivity: +cs.value });
  $('#v-cbridge').onchange = (ev) => confSave({ conf_bridge_um: ev.target.value === '' ? null : +ev.target.value });
  $('#v-cadj').onchange = (ev) => confSave({ conf_adjust_um: ev.target.value === '' ? 0 : +ev.target.value });
  confStale();
  setupGates();
  loadFrame();
  loadScatter();
}

// The overlay always shows the current confluence settings; the numbers come from the saved
// masks until they are redrawn for every image.
function confStale() {
  const box = $('#v-cstale');
  if (!box) return;
  const e = S.st.experiment;
  if (!e.mask_stale) { box.innerHTML = ''; return; }
  const n = e.movies.length * e.hours.length;
  box.innerHTML = `<div class="info" style="margin:0">${ICON.info}<span>The overlay shows these settings; confluence and colony numbers still come from the masks made ${e.settings.conf_sensitivity === 0.5 && e.settings.conf_bridge_um == null && !e.settings.conf_adjust_um ? 'with the earlier method' : 'before the change'}. <button class="btn sm primary" id="v-remask" style="margin-top:6px">Apply to all ${n.toLocaleString()} images</button><br><span class="small muted">Redraws only the confluence (nuclei and tracks are kept); runs in the background.</span></span></div>`;
  $('#v-remask').onclick = async () => {
    try { await api('remask', {}); startPolling(); toast('Redrawing confluence for every image…'); } catch (err) { fail(err); }
  };
}

// ---------------------------------------------------------------- leaving out blurry images
function movieLabel(m) {
  const ex = S.st.experiment.settings.excluded || [];
  const mv = `${m.well}_${m.field}`;
  const n = ex.filter((x) => x.startsWith(mv + '@')).length;
  const out = ex.includes(m.well) || ex.includes(mv) || (S.st.experiment.excluded_wells || []).includes(m.well);
  return `${m.well} · ${esc(condOfWell(m.well))} · field ${m.field}${out ? ' · left out' : n ? ` · ${n} image${n === 1 ? '' : 's'} left out` : ''}`;
}

function useResState() {
  const ex = S.st.experiment.settings.excluded || [];
  const mv = `${S.v.well}_${S.v.field}`;
  if (ex.includes(S.v.well)) return 'well';
  if (ex.includes(mv) || (S.st.experiment.excluded_wells || []).includes(S.v.well)) return 'field';
  if (ex.includes(`${mv}@${S.v.frame}`)) return 'image';
  return 'yes';
}

function updateUseRes() {
  if (!$('#ex-flag')) return;
  const st = useResState();
  $$('[data-useres]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.useres === st));
  const fl = $('#ex-flag');
  fl.hidden = st === 'yes';
  fl.textContent = st === 'well' ? `Well ${S.v.well} is left out of all results` : st === 'field' ? 'This field is left out of all results' : 'This image is left out of all results';
  const e = S.st.experiment, ex = e.settings.excluded || [], mv = `${S.v.well}_${S.v.field}`, nF = e.hours.length;
  const frames = ex.filter((x) => x.startsWith(mv + '@')).map((x) => +x.split('@')[1]).sort((a, b) => a - b);
  const pos = (f) => `left:calc(${nF > 1 ? f / (nF - 1) * 100 : 0}% + ${8 - 16 * (nF > 1 ? f / (nF - 1) : 0)}px)`;
  const blurHere = ((S.v.blur && S.v.blur.suggestions) || []).filter((b) => b.movie === mv);
  $('#ex-ticks').innerHTML = frames.map((f) => `<span style="${pos(f)}" title="${num(e.hours[f])} h left out"></span>`).join('')
    + blurHere.map((b) => `<span style="${pos(b.frame)};background:#F7B955" title="${num(e.hours[b.frame])} h looks blurry (${Math.round(b.sharpness * 100)}% as sharp as the images around it)"></span>`).join('');
  $('#ex-list').innerHTML = frames.length ? `<span class="muted">Left out in this field:</span>${frames.map((f) => `<span class="chip" style="gap:4px"><button type="button" class="link" data-exgo="${f}" title="Go to this image">${num(e.hours[f])} h</button><button type="button" class="x-btn" data-exback="${f}" aria-label="Bring back the image at ${num(e.hours[f])} h">${ICON.x}</button></span>`).join('')}${frames.length > 1 ? '<button type="button" class="btn sm ghost" id="ex-all-back">Bring all back</button>' : ''}` : '';
  $$('[data-exgo]').forEach((b) => b.onclick = () => goFrame(+b.dataset.exgo));
  $$('[data-exback]').forEach((b) => b.onclick = () => saveExcluded(ex.filter((x) => x !== `${mv}@${b.dataset.exback}`)));
  const ab = $('#ex-all-back'); if (ab) ab.onclick = () => saveExcluded(ex.filter((x) => !x.startsWith(mv + '@')));
  const opt = $('#movie') && $('#movie').selectedOptions[0];
  const m = e.movies.find((x) => x.well === S.v.well && x.field === S.v.field);
  if (opt && m) opt.textContent = movieLabel(m).replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"');
}

async function saveExcluded(ex, message) {
  try {
    const r = await api('settings', { excluded: ex });
    S.st = r.state; markSaved(); S.v.ver++;
    if (message) toast(message);
    updateUseRes();
    loadFrame();
    loadChecks();
  } catch (err) { fail(err); }
}

// ---------------------------------------------------------------- checks: blurry images, debris
function debrisShown() { return S.v.showDebris !== false && S.v.debris && S.v.debris.total > 0; }

async function loadChecks() {
  if (S.view !== 'viewer') return;
  const [bl, db] = await Promise.all([api('focus').catch(() => null), api('debris').catch(() => null)]);
  if (S.view !== 'viewer') return;
  S.v.blur = bl; S.v.debris = db;
  renderChecks();
  updateUseRes();
  if (debrisShown()) loadCells(); else drawIds();
}

const pctTxt = (v) => (v == null ? '–' : `${Math.round(v * 100)}%`);

function renderChecks() {
  const bx = $('#chk-blur'), dx = $('#chk-debris');
  if (!bx || !dx) return;
  const e = S.st.experiment, bl = S.v.blur, db = S.v.debris;
  // blurry images
  if (!bl) bx.innerHTML = '';
  else {
    const thrSel = `<select class="input" id="blur-thr" style="height:30px;font-size:12px;padding:0 6px" aria-label="Blurry when less sharp than">${[0.4, 0.5, 0.6, 0.7, 0.8].map((v) => `<option value="${v}" ${Math.abs(bl.threshold - v) < 1e-6 ? 'selected' : ''}>${Math.round(v * 100)}%</option>`).join('')}</select>`;
    const sg = bl.suggestions || [];
    const name = (b) => `${b.well} · ${b.field} · ${num(b.hours)} h`;
    bx.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><strong style="font-size:14px">Blurry images</strong>
        ${bl.measured ? `<span class="small muted" style="display:flex;gap:6px;align-items:center">under ${thrSel} as sharp as the images around them</span>` : ''}</div>
      ${!bl.measured ? `<p class="small muted" style="margin:6px 0">Mitosight measures how sharp every image is and points out the ones much less sharp than the images before and after them. This experiment was analysed before that. <button type="button" class="btn sm" id="blur-check">Check the images</button> <span class="small muted">(reads each phase image once)</span></p>`
        : !sg.length ? `<p class="small muted" style="margin:6px 0">No image is much less sharp than the ones around it.${bl.dismissed ? ` ${bl.dismissed} marked as fine.` : ''}</p>`
        : `<p class="small" style="margin:6px 0">${sg.length} image${sg.length === 1 ? '' : 's'} look${sg.length === 1 ? 's' : ''} blurry (amber marks on the time bar). Click one to look at it.</p>
          <div class="ex-list">${sg.slice(0, 40).map((b, i) => `<span class="chip" style="gap:4px"><button type="button" class="link" data-blurgo="${i}" title="Go to this image">${esc(name(b))}</button><span class="small muted">${Math.round(b.sharpness * 100)}%</span><button type="button" class="btn sm ghost" data-blurout="${i}" title="Leave this image out of the results">Leave out</button><button type="button" class="btn sm ghost" data-blurok="${i}" title="It is fine: stop suggesting it">Fine</button></span>`).join('')}${sg.length > 40 ? `<span class="small muted">and ${sg.length - 40} more</span>` : ''}</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"><button type="button" class="btn sm" id="blur-all-out">Leave all ${sg.length} out</button><button type="button" class="btn sm ghost" id="blur-all-ok">They are all fine</button></div>`}`;
    const goTo = (b, sel) => {
      const same = S.v.well === b.well && S.v.field === b.field;
      S.v.well = b.well; S.v.field = b.field; S.v.frame = b.frame; if (sel !== undefined) S.v.sel = sel;
      if (same) { loadFrame(); loadScatter(); selInfo(); } else renderViewer();
    };
    $$('[data-blurgo]').forEach((x) => x.onclick = () => goTo(sg[+x.dataset.blurgo]));
    const ex = () => S.st.experiment.settings.excluded || [];
    $$('[data-blurout]').forEach((x) => x.onclick = () => saveExcluded(ex().concat([sg[+x.dataset.blurout].tag]), 'Left out of the results.'));
    const okSave = async (tags, msg) => { try { const r = await api('settings', { focus_ok: (S.st.experiment.settings.focus_ok || []).concat(tags) }); S.st = r.state; markSaved(); toast(msg); loadChecks(); } catch (err) { fail(err); } };
    $$('[data-blurok]').forEach((x) => x.onclick = () => okSave([sg[+x.dataset.blurok].tag], 'Marked as fine.'));
    const ao = $('#blur-all-out'); if (ao) ao.onclick = () => saveExcluded(ex().concat(sg.map((b) => b.tag)), `${sg.length} images left out of the results.`);
    const ak = $('#blur-all-ok'); if (ak) ak.onclick = () => okSave(sg.map((b) => b.tag), 'Marked as fine.');
    const bc = $('#blur-check'); if (bc) bc.onclick = async () => { try { await api('focus_check', {}); startPolling(); } catch (err) { fail(err); } };
    const bt = $('#blur-thr'); if (bt) bt.onchange = async () => { try { const r = await api('settings', { focus_threshold: +bt.value }); S.st = r.state; markSaved(); loadChecks(); } catch (err) { fail(err); } };
    S.v.goTo = goTo;
  }
  // suggested removals, learned from hers
  if (!db) { dx.innerHTML = ''; return; }
  if (!db.ready) {
    dx.innerHTML = `<strong style="font-size:14px">Suggested removals</strong>
      <p class="small muted" style="margin:6px 0">Remove objects that are not cells (click one, then Delete or “Remove in every image”). After ${db.need} removals, Mitosight learns what you remove and suggests more like it${db.n_pos ? ` (${db.n_pos} removed so far)` : ''}.</p>`;
    return;
  }
  const here = (S.v.cells || []).filter((c) => c.debris != null);
  const cv = db.cv || {};
  dx.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><strong style="font-size:14px">Suggested removals</strong>
      <span class="small muted" style="display:flex;gap:6px;align-items:center">when at least <select class="input" id="db-thr" style="height:30px;font-size:12px;padding:0 6px" aria-label="Suggest when at least this sure">${[0.5, 0.6, 0.7, 0.8, 0.9].map((v) => `<option value="${v}" ${Math.abs(db.threshold - v) < 1e-6 ? 'selected' : ''}>${Math.round(v * 100)}%</option>`).join('')}</select> sure</span></div>
    <p class="small muted" style="margin:6px 0">Learned from the ${db.n_pos_tracks} objects you removed${db.n_kept ? ` and ${db.n_kept} you marked “not debris”` : ''}, mostly by ${esc((db.top || []).join(', '))}. Tested on objects it had not seen, it found ${pctTxt(cv.recall)} of your removals and flagged ${pctTxt(cv.flagged)} of the other objects (some may be debris you have not removed yet).</p>
    <p class="small" style="margin:6px 0"><strong>${db.total}</strong> object${db.total === 1 ? '' : 's'} suggested in the experiment${here.length ? `, ${here.length} in this image (pink dashed circles)` : ''}.</p>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <label class="chip"><input type="checkbox" id="db-show" ${S.v.showDebris !== false ? 'checked' : ''}>Show in the image</label>
      ${db.total ? `<button type="button" class="btn sm" id="db-next" title="Go to the next suggestion and select it">Review next</button>` : ''}
      ${here.length ? `<button type="button" class="btn sm" id="db-here">Remove the ${here.length} here</button>` : ''}
      ${db.total ? `<button type="button" class="btn sm ghost" id="db-all">Remove all ${db.total}</button>` : ''}</div>`;
  $('#db-show').onchange = (ev) => { S.v.showDebris = ev.target.checked; if (debrisShown()) loadCells(); else drawIds(); };
  $('#db-thr').onchange = async (ev) => { try { const r = await api('settings', { debris_threshold: +ev.target.value }); S.st = r.state; markSaved(); loadChecks(); } catch (err) { fail(err); } };
  const nx = $('#db-next');
  if (nx) nx.onclick = () => {
    const list = db.suggestions || [];
    if (!list.length) return;
    S.v.dbIdx = ((S.v.dbIdx == null ? -1 : S.v.dbIdx) + 1) % list.length;
    const t = list[S.v.dbIdx];
    S.v.goTo({ well: t.well, field: t.field, frame: t.frame }, t.key);
  };
  const removeTracks = async (keys, msg) => { try { await api('debris_remove', { tracks: keys }); afterRemoval(msg); } catch (err) { fail(err); } };
  const dh = $('#db-here'); if (dh) dh.onclick = () => removeTracks(here.map((c) => c.key), `Removed ${here.length} suggested object${here.length === 1 ? '' : 's'} from every image.`);
  const da = $('#db-all');
  if (da) da.onclick = () => {
    if (da.dataset.armed !== '1') { da.dataset.armed = '1'; da.textContent = `Click again to remove ${db.total}`; setTimeout(() => { if (da.isConnected) { da.dataset.armed = ''; da.textContent = `Remove all ${db.total}`; } }, 4000); return; }
    removeTracks((db.suggestions || []).map((x) => x.key), `Removed ${db.total} suggested objects from every image.`);
  };
}

function setUseRes(what) {
  const ex0 = S.st.experiment.settings.excluded || [];
  const w = S.v.well, mv = `${w}_${S.v.field}`, img = `${mv}@${S.v.frame}`;
  const h = num(S.st.experiment.hours[S.v.frame]);
  let ex = ex0.filter((x) => x !== w && x !== mv);
  let msg;
  if (what === 'yes') { ex = ex.filter((x) => x !== img); msg = `${w} field ${S.v.field} at ${h} h is used in the results.`; }
  if (what === 'image') { if (!ex.includes(img)) ex.push(img); msg = `${w} field ${S.v.field} at ${h} h is left out. The other time points are still used.`; }
  if (what === 'field') { ex = ex.filter((x) => !x.startsWith(mv + '@')).concat([mv]); msg = `${w} field ${S.v.field} is left out at every time point.`; }
  if (what === 'well') { ex = ex.filter((x) => !x.startsWith(w + '_')).concat([w]); msg = `Well ${w} is left out of all results.`; }
  saveExcluded(ex, msg);
}

function toggleImage() {
  const st = useResState();
  if (st === 'field' || st === 'well') return toast('This whole field is left out; use “Yes” to bring it back first.');
  setUseRes(st === 'image' ? 'yes' : 'image');
}

function togglePlay() {
  const b = $('#play');
  if (S.v.playing) { stopPlay(); if (b) { b.innerHTML = ICON.play; b.setAttribute('aria-label', 'Play'); } loadFrame(); loadScatter(); return; }
  S.v.playing = true;
  if (b) { b.innerHTML = ICON.pause; b.setAttribute('aria-label', 'Pause'); }
  advance();
}

let scatterT;
function goFrame(f) {
  const nF = S.st.experiment.hours.length;
  S.v.frame = clamp(f, 0, nF - 1);
  loadFrame();
  clearTimeout(scatterT);
  scatterT = setTimeout(loadScatter, 200);
}

function advance() {
  if (!S.v.playing || S.view !== 'viewer') return;
  const nF = S.st.experiment.hours.length;
  S.v.frame = (S.v.frame + 1) % nF;
  loadFrame();
}

function frameUrl(f) {
  const e = S.st.experiment;
  const layers = Array.from(S.v.layers).filter((k) => k !== 'cl').sort().join(',');  // circles are drawn on top, not in the picture
  return `/api/frame?well=${S.v.well}&field=${S.v.field}&frame=${f}&layers=${layers}&ow=${S.v.ow}&sel=${encodeURIComponent(S.v.sel || '')}&v=${encodeURIComponent((e.run || '') + '-' + (e.settings.gate_green || 'a') + '-' + (e.settings.gate_red || 'a') + '-' + S.v.ver)}`;
}

const prefetched = new Map();
function prefetch(f) {
  const nF = S.st.experiment.hours.length;
  if (f < 0 || f >= nF) return;
  const u = frameUrl(f);
  if (prefetched.has(u)) return;
  const im = new Image();
  im.src = u;
  prefetched.set(u, im);
  if (prefetched.size > 40) prefetched.delete(prefetched.keys().next().value);
}

function loadFrame() {
  const img = $('#frame-img');
  if (!img) return;
  const e = S.st.experiment;
  const f = S.v.frame;
  const h = e.hours[f] || 0;
  S.v.t0 = performance.now();
  img.src = frameUrl(f);
  const sc = $('#scrub'); if (sc) sc.value = f;
  const fn = $('#f-num'); if (fn && document.activeElement !== fn) fn.value = f + 1;
  $('#ov-time').textContent = `t = ${num(h)} h`;
  $('#t-label').textContent = `${num(h)} h / ${num(e.hours[e.hours.length - 1])} h`;
  $('#f-label').textContent = `frame ${f + 1} of ${e.hours.length}`;
  prefetch(f + 1);
  if (S.v.playing) prefetch(f + 2); else prefetch(f - 1);
  updateUseRes();
  if (S.v.ids || S.v.sel || S.v.spot || S.v.layers.has('cl') || movieRemovals().length || debrisShown()) loadCells(); else { S.v.cells = null; S.v.patches = []; drawIds(); }
  updateRemovedList();
  if (!S.v.playing) {
    api(`stats?well=${S.v.well}&field=${S.v.field}&frame=${f}`).then((st) => {
      const d = $('#st-det');
      if (d) {
        d.textContent = st.detected; $('#st-cl').textContent = st.colourless; $('#st-conf').textContent = st.confluence == null ? '–' : st.confluence + '%';
        $('#st-col').textContent = st.colonies == null ? '–' : st.colonies;
        $('#st-cola').textContent = st.colony_area == null ? '–' : `${Math.round(st.colony_area).toLocaleString()} µm²`;
        const pc = $('#st-pc-box');
        if (pc) { pc.hidden = st.phase_cells == null; $('#st-pc').textContent = st.phase_cells == null ? '–' : `${st.phase_cells} · ${st.phase_nocolour}`; }
      }
    }).catch(() => {});
  }
}

async function loadCells() {
  const want = `${S.v.well}|${S.v.field}|${S.v.frame}`;
  try {
    const d = await api(`frame_cells?well=${S.v.well}&field=${S.v.field}&frame=${S.v.frame}`);
    if (want !== `${S.v.well}|${S.v.field}|${S.v.frame}`) return;  // moved on meanwhile
    S.v.cells = d.cells;
    S.v.patches = d.patches || [];
    S.v.cellsAt = want;
    drawIds();
    selInfo();
    if (S.v.debris && S.v.debris.ready) renderChecks();  // "n in this image"
  } catch (e) { /* not critical */ }
}

function drawIds() {
  const svg = $('#ids');
  if (!svg) return;
  const e = S.st.experiment;
  const npx = e.derived.nucleus_px || 20;
  const k = S.v.shape[1] / (svg.clientWidth || S.v.shape[1]);  // image pixels per screen pixel
  const fs = Math.max(npx * 0.7, 12 * k);
  if (!S.v.cells) { svg.innerHTML = ''; return; }
  let out = '';
  const cross = (x, y, r, col, w) => `<path d="M${x - r} ${y - r}L${x + r} ${y + r}M${x + r} ${y - r}L${x - r} ${y + r}" stroke="${col}" stroke-width="${w}" stroke-linecap="round" fill="none"/>`;
  const rw = Math.max(2, 2.2 * k).toFixed(1);
  for (const c of S.v.cells) if (c.removed) out += cross(c.x, c.y, npx * 0.32, '#FF9A3C', rw);
  if (S.v.showDebris !== false) for (const c of S.v.cells) if (c.debris != null) out += `<circle cx="${c.x}" cy="${c.y}" r="${(npx * 0.7).toFixed(1)}" fill="none" stroke="#F472D0" stroke-width="${rw}" stroke-dasharray="${(4 * k).toFixed(1)} ${(3 * k).toFixed(1)}"><title>Suggested as debris (${Math.round(c.debris * 100)}%)</title></circle>`;
  for (const p of S.v.patches || []) out += cross(p.x, p.y, npx * 0.45, '#FF9A3C', rw) + `<circle cx="${p.x}" cy="${p.y}" r="${(npx * 0.75).toFixed(1)}" fill="none" stroke="#FF9A3C" stroke-width="${rw}" stroke-dasharray="${(4 * k).toFixed(1)} ${(3 * k).toFixed(1)}"/>`;
  if (S.v.spot && S.v.spot.frame === S.v.frame) out += `<circle cx="${S.v.spot.x}" cy="${S.v.spot.y}" r="${(npx * 0.5).toFixed(1)}" fill="none" stroke="#FFFFFF" stroke-width="${rw}"/>`;
  for (const c of S.v.cells) {
    const sel = c.key === S.v.sel;
    const col = sel ? '#FFFFFF' : c.excluded ? '#6B7480' : PH_TXT[c.call] || '#FFFFFF';
    if ((c.cl ?? c.interp) && !c.removed && (S.v.layers.has('cl') || sel)) out += clCircle(c, npx, k, sel);
    if (!S.v.ids && !sel) continue;
    if (S.v.ids || sel) out += `<text x="${c.x}" y="${(c.y - npx * 0.62).toFixed(1)}" text-anchor="middle" font-size="${(sel ? fs * 1.25 : fs).toFixed(1)}" fill="${col}" stroke-width="${(fs / 4).toFixed(1)}">${c.id}</text>`;
  }
  svg.innerHTML = out;
}

// Plain words for one colourless cell: how long it has been without colour, what it was before.
function clWords(c) {
  const was = c.cl_was != null ? ` (it was ${PH_LABEL[c.cl_was]})` : '';
  const since = c.cl_since_h != null ? `lost its colour ${num(c.cl_since_h)} h ago${was}` : 'has no colour yet';
  const until = c.cl_until_h != null ? `, coloured again ${num(c.cl_until_h)} h later` : '';
  return `${since}${until}`;
}

function clCircle(c, npx, k, sel) {
  const r = (npx * 0.55).toFixed(1), w = Math.max(2, 2 * k), d = `${(5 * k).toFixed(1)} ${(4 * k).toFixed(1)}`;
  const tip = `<title>Colourless cell ${c.id}: ${clWords(c)}. Followed on phase contrast; not in Nuclei here or the phase gates. Click to see it.</title>`;
  return `<g class="cl-mark">${tip}<circle cx="${c.x}" cy="${c.y}" r="${r}" fill="none" stroke="#000" stroke-opacity=".7" stroke-width="${(w + 2 * k).toFixed(1)}" stroke-dasharray="${d}"/>`
    + `<circle cx="${c.x}" cy="${c.y}" r="${r}" fill="none" stroke="${sel ? '#fff' : '#D2D6DC'}" stroke-width="${(sel ? w * 1.5 : w).toFixed(1)}" stroke-dasharray="${d}"/></g>`;
}

async function pickCell(ev) {
  const svg = $('#ids');
  const rect = svg.getBoundingClientRect();
  const x = (ev.clientX - rect.left) / rect.width * S.v.shape[1];
  const y = (ev.clientY - rect.top) / rect.height * S.v.shape[0];
  if (!S.v.cells || S.v.cellsAt !== `${S.v.well}|${S.v.field}|${S.v.frame}`) {
    try { S.v.cells = (await api(`frame_cells?well=${S.v.well}&field=${S.v.field}&frame=${S.v.frame}`)).cells; S.v.cellsAt = `${S.v.well}|${S.v.field}|${S.v.frame}`; } catch (e) { return; }
  }
  const npx = S.st.experiment.derived.nucleus_px || 20;
  let best = null, bd = (npx * 1.2) ** 2;
  for (const c of S.v.cells) { const d = (c.x - x) ** 2 + (c.y - y) ** 2; if (d < bd) { bd = d; best = c; } }
  const nearPatch = (S.v.patches || []).find((p) => (p.x - x) ** 2 + (p.y - y) ** 2 < (npx * 0.9) ** 2);
  S.v.sel = best && !nearPatch ? best.key : null;
  S.v.click = { x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, frame: S.v.frame };
  S.v.spot = !S.v.sel && (nearPatch || S.v.layers.has('confluence')) ? { ...S.v.click, patch: nearPatch || null } : null;
  loadFrame();
  selInfo();
}

const EXP_LAYER_NAMES = { phase: 'phase contrast', red: 'mCherry-Geminin', green: 'PIP-mVenus', bgsub: 'background removed', masks: 'nucleus outlines', cl: 'colourless cells', confluence: 'confluence area' };

function renderExportPanel() {
  const box = $('#exp-panel');
  if (!box) return;
  box.hidden = !S.v.expOpen;
  if (!S.v.expOpen) return;
  const e = S.st.experiment;
  const o = S.v.exp || (S.v.exp = { fmt: 'png', scale: 2, time: true, bar: true, label: 'field', legend: false, text: 'medium', area: 'all', crop: 100, when: 'now', hours: '', strip: false });
  const shape = S.v.shape || [1040, 1408];
  const sc = o.fmt === 'svg' ? 1 : o.scale;
  const cw = o.area === 'cell' && S.v.sel ? Math.round(o.crop / e.settings.pixel_um) : shape[1];
  const chh = o.area === 'cell' && S.v.sel ? cw : shape[0];
  const cm = (cw * sc / 300 * 2.54).toFixed(1);
  const shown = ['phase', 'green', 'red', 'bgsub', 'masks', 'cl', 'confluence'].filter((k) => S.v.layers.has(k)).map((k) => EXP_LAYER_NAMES[k]);
  if (S.v.ids) shown.push('cell numbers');
  const seg = (name, items) => `<div class="seg" role="group" aria-label="${name}">${items.map(([v, label, title]) => `<button type="button" data-exo="${name}" data-v="${v}" aria-pressed="${String(o[name]) === String(v)}" ${title ? `title="${title}"` : ''}>${label}</button>`).join('')}</div>`;
  box.innerHTML = `<div class="exp-grid">
    <div class="exp-row"><span class="exp-l">Format</span>${seg('fmt', [['png', 'PNG', 'For slides and posters'], ['tif', 'TIFF', 'What most journals ask for'], ['svg', 'SVG', 'Editable in Illustrator, Inkscape or Affinity: the image pixels are unchanged and every outline, number and label is a sharp vector']])}</div>
    ${o.fmt === 'svg' ? `<div class="exp-row"><span class="exp-l">Size</span><span class="small muted">Camera pixels (${cw} × ${chh}) with vector annotations, sharp at any size</span></div>`
      : `<div class="exp-row"><span class="exp-l">Size</span>${seg('scale', [[1, '1×', 'The camera pixels, nothing added'], [2, '2×', 'Each camera pixel drawn as 2 × 2, so outlines and text are finer'], [4, '4×', 'Each camera pixel drawn as 4 × 4: the finest outlines and text']])}<span class="small muted">${cw * sc} × ${chh * sc} px · ${cm} cm wide at 300 dpi. Camera pixels are repeated, never smoothed.</span></div>`}
    <div class="exp-row"><span class="exp-l">Shows</span><span class="small">${shown.length ? esc(shown.join(', ')) : 'nothing: turn layers on above'}</span><span class="small muted">as in the viewer; change it with the layer buttons above</span></div>
    <div class="exp-row"><span class="exp-l">Add</span>
      <label class="chip"><input type="checkbox" data-exc="time" ${o.time ? 'checked' : ''}>Time</label>
      <label class="chip"><input type="checkbox" data-exc="bar" ${o.bar ? 'checked' : ''}>Scale bar</label>
      <label class="chip"><input type="checkbox" data-exc="legend" ${o.legend ? 'checked' : ''}>Phase legend</label></div>
    <div class="exp-row"><label class="exp-l" for="exp-label">Label</label><select class="input" id="exp-label" style="height:36px;flex:0 1 200px">${[['field', `${S.v.well} · field ${S.v.field}`], ['condition', 'Condition name'], ['none', 'None']].map(([v, n]) => `<option value="${v}" ${o.label === v ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>
      <label class="small muted" for="exp-text" style="margin-left:8px">Text size</label><select class="input" id="exp-text" style="height:36px;flex:0 1 130px">${['small', 'medium', 'large'].map((v) => `<option value="${v}" ${o.text === v ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
    <div class="exp-row"><span class="exp-l">Area</span>${seg('area', [['all', 'Whole image'], ['cell', 'Follow the selected cell', 'A square around the selected cell, following it and then its daughters']])}
      ${o.area === 'cell' ? (S.v.sel ? `<span class="unit-input" style="flex:0 0 130px"><input id="exp-crop" type="number" min="10" max="2000" step="10" value="${o.crop}" aria-label="Square size"><span>µm</span></span><span class="small muted">around cell ${esc(S.v.sel.split('-')[2])}</span>` : '<span class="small" style="color:#FF9A3C">Click a cell in the image first.</span>') : ''}</div>
    <div class="exp-row"><span class="exp-l">Time points</span>${seg('when', [['now', `This image (${num(e.hours[S.v.frame])} h)`], ['several', 'Several']])}
      ${o.when === 'several' ? `<input class="input" id="exp-hours" style="flex:1 1 200px;height:36px" placeholder="hours, e.g. 0, 24, 48, 72" value="${esc(o.hours)}" aria-label="Hours to export"><label class="chip"><input type="checkbox" data-exc="strip" ${o.strip ? 'checked' : ''}>Also as one strip</label>` : ''}</div>
    <div class="exp-row" style="justify-content:flex-end"><span class="small muted" style="margin-right:auto">Saved in the experiment folder, under Figures › Images.</span><button type="button" class="btn primary" id="exp-go">Export</button></div>
  </div>`;
  $$('[data-exo]').forEach((b) => b.onclick = () => { const k = b.dataset.exo, v = b.dataset.v; o[k] = k === 'scale' ? +v : v; renderExportPanel(); });
  $$('[data-exc]').forEach((c) => c.onchange = () => { o[c.dataset.exc] = c.checked; });
  $('#exp-label').onchange = (ev) => { o.label = ev.target.value; };
  $('#exp-text').onchange = (ev) => { o.text = ev.target.value; };
  const crop = $('#exp-crop'); if (crop) crop.onchange = () => { o.crop = Math.max(10, +crop.value || 100); renderExportPanel(); };
  const hrs = $('#exp-hours'); if (hrs) hrs.oninput = () => { o.hours = hrs.value; };
  $('#exp-go').onclick = exportImage;
}

async function exportImage() {
  const o = S.v.exp, btn = $('#exp-go');
  const body = { well: S.v.well, field: S.v.field, fmt: o.fmt, scale: o.scale, layers: [...S.v.layers], numbers: !!S.v.ids,
    time: o.time, bar: o.bar, legend: o.legend, label: o.label, text: o.text, strip: o.when === 'several' && o.strip, outline: S.v.ow };
  if (o.when === 'several') {
    const hs = (o.hours || '').split(/[,;\s]+/).map((x) => parseFloat(x)).filter((x) => Number.isFinite(x));
    if (!hs.length) { toast('Type the hours to export, e.g. 0, 24, 48, 72.'); $('#exp-hours').focus(); return; }
    body.hours = hs;
  } else body.frames = [S.v.frame];
  if (o.area === 'cell') {
    if (!S.v.sel) { toast('Click a cell in the image first.'); return; }
    body.sel = S.v.sel; body.crop_um = o.crop;
  }
  btn.disabled = true; btn.textContent = 'Exporting…';
  try {
    const r = await api('export_image', body);
    const n = r.paths.length;
    toast(`Saved ${n === 1 ? 'the image' : n + ' files'} (${{ png: 'PNG', tif: 'TIFF', svg: 'SVG' }[o.fmt]}).`, { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.paths[n - 1] }).catch(fail) }, ms: 12000 });
  } catch (err) { fail(err); }
  btn.disabled = false; btn.textContent = 'Export';
}

function movieRemovals() {
  const e = S.st && S.st.experiment;
  if (!e || !e.settings || !e.settings.removed) return [];
  const mv = `${S.v.well}_${S.v.field}`;
  return e.settings.removed.map((r, i) => ({ ...r, i })).filter((r) => r.movie === mv);
}

async function handRemove(what, extra) {
  const c = (S.v.cells || []).find((x) => x.key === S.v.sel);
  const at = what === 'patch' ? (S.v.spot || (S.v.click && S.v.click.frame === S.v.frame ? S.v.click : null)) : c;
  if (!at) return;
  try {
    await api('remove', { well: S.v.well, field: S.v.field, frame: S.v.frame, x: at.x, y: at.y, what, ...(extra || {}) });
    afterRemoval(what === 'patch' ? (extra && extra.every ? 'Confluence area not counted in any image of this field' : 'Confluence area not counted in this image')
      : what === 'track' ? 'Removed from every image (whole track)' : 'Removed from the counts in this image');
  } catch (err) { fail(err); }
}

async function handPutBack(body, message) {
  try { await api('unremove', body); afterRemoval(message || 'Counted again'); } catch (err) { fail(err); }
}

async function afterRemoval(message) {
  S.v.sel = null; S.v.spot = null; S.v.click = null;
  S.v.ver++;
  markSaved();
  await refreshState();
  loadFrame(); loadScatter(); selInfo(); loadChecks();
  if (message) toast(message);
}

const RM_LABEL = { object: 'nucleus, this image', track: 'whole track', patch: 'confluence area' };

function updateRemovedList() {
  const box = $('#rm-list');
  if (!box) return;
  const e = S.st.experiment, rs = movieRemovals();
  if (!rs.length) { box.innerHTML = ''; return; }
  const n = (k) => rs.filter((r) => r.what === k).length;
  const parts = [[n('object'), 'nucleus', 'nuclei'], [n('track'), 'track', 'tracks'], [n('patch'), 'confluence area', 'confluence areas']]
    .filter(([c]) => c).map(([c, a, b]) => `${c} ${c === 1 ? a : b}`);
  const when = (r) => r.frame < 0 ? 'every image' : `${num(e.hours[r.frame])} h`;
  box.innerHTML = `<details class="rm-details"><summary><span class="muted">Removed by hand in this field:</span> ${parts.join(' · ')}</summary>
    <div class="ex-list">${rs.map((r) => `<span class="chip" style="gap:4px"><button type="button" class="link" data-rmgo="${Math.max(0, r.frame)}" title="Go to this image">${when(r)}</button><span class="small muted">${RM_LABEL[r.what]}</span><button type="button" class="x-btn" data-rmback="${r.i}" aria-label="Count again: ${RM_LABEL[r.what]} at ${when(r)}" title="Count again">${ICON.x}</button></span>`).join('')}
    ${rs.length > 1 ? '<button type="button" class="btn sm ghost" id="rm-all-back">Count all again</button>' : ''}</div></details>`;
  const det = box.querySelector('details');
  if (S.v.rmOpen) det.open = true;
  det.ontoggle = () => { S.v.rmOpen = det.open; };
  $$('[data-rmgo]').forEach((b) => b.onclick = () => goFrame(+b.dataset.rmgo));
  $$('[data-rmback]').forEach((b) => b.onclick = () => handPutBack({ index: +b.dataset.rmback }));
  const all = $('#rm-all-back');
  if (all) all.onclick = () => handPutBack({ movie: `${S.v.well}_${S.v.field}` }, 'Everything in this field is counted again');
}

function selInfo() {
  const box = $('#sel-info');
  if (!box) return;
  if (S.v.expOpen && S.v.exp && S.v.exp.area === 'cell') renderExportPanel();
  if (!S.v.sel && S.v.spot && S.v.spot.frame === S.v.frame) {
    const p = S.v.spot.patch;
    box.innerHTML = p
      ? `<div class="sel-info"><strong>Confluence area</strong><span style="color:#FF9A3C">not counted ${p.every ? 'in any image of this field' : 'in this image'} (removed by hand)</span>
        <span style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap"><button class="btn sm" id="sp-back">Count it again</button><button class="btn sm" id="sel-clear" aria-label="Clear selection">${ICON.x}</button></span></div>`
      : `<div class="sel-info"><strong>Confluence area</strong><span class="muted">debris or an empty patch counted as cells?</span>
        <span style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap"><button class="btn sm" id="sp-rm" title="Leave the blue area under this spot out of confluence and colonies in this image">Don't count, this image</button><button class="btn sm" id="sp-rm-all" title="Leave whatever covers this spot out of confluence and colonies in every image of this field. Only for debris that stays in place: a colony that grows over the spot later is left out too.">Every image</button><button class="btn sm" id="sel-clear" aria-label="Clear selection">${ICON.x}</button></span></div>`;
    $('#sel-clear').onclick = () => { S.v.spot = null; drawIds(); selInfo(); };
    const back = $('#sp-back'); if (back) back.onclick = () => handPutBack({ index: p.rid }, 'Confluence area counted again');
    const r1 = $('#sp-rm'); if (r1) r1.onclick = () => handRemove('patch');
    const r2 = $('#sp-rm-all'); if (r2) r2.onclick = () => handRemove('patch', { every: true });
    return;
  }
  if (!S.v.sel) { box.innerHTML = ''; return; }
  const c = (S.v.cells || []).find((x) => x.key === S.v.sel);
  const [w, f, id] = S.v.sel.split('-');
  const now = c ? (c.removed ? `<span style="color:#FF9A3C">removed by hand (${c.removed === 'track' ? 'every image' : 'this image'})</span>`
    : `<span style="color:${(c.cl ?? c.interp) ? '#C9CED4' : PH_TXT[c.call]}">${(c.cl ?? c.interp) ? `Colourless: no green or red nucleus here. It ${clWords(c)}; phase contrast still shows the cell, so it is followed (not counted in Nuclei here or the gates). If nothing is there, Remove in every image.` : c.interp ? `${PH_LABEL[c.call]}, too faint to outline: followed on phase contrast` : PH_LABEL[c.call]}</span>`) : '<span class="muted">not in this frame</span>';
  const sug = c && c.debris != null ? `<span style="color:#F472D0">suggested as debris (${Math.round(c.debris * 100)}% sure)</span>` : '';
  const rm = !c ? '' : c.removed
    ? `<button class="btn sm" id="sel-back">Count it again</button>`
    : `<button class="btn sm" id="sel-rm" title="Not a cell (debris, a bright spot, a double count): leave it out of the counts in this image only. Key: Delete">Remove here</button><button class="btn sm" id="sel-rm-all" title="Leave this object out of every image and every result: its whole track, from when it appears until it divides or disappears">Remove in every image</button>`
      + (S.v.layers.has('confluence') && S.v.click && S.v.click.frame === S.v.frame ? `<button class="btn sm" id="sel-rm-area" title="Leave the blue area you clicked out of confluence and colonies in this image">Don't count its confluence area</button>` : '');
  box.innerHTML = `<div class="sel-info"><strong>Cell ${esc(id)}</strong><span class="muted">${esc(w)} · field ${esc(f)}</span>${now}${sug}${sug ? '<button class="btn sm" id="sel-keep" title="It is a cell: stop suggesting it, and teach the model">Not debris</button>' : ''}
    <span style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">${rm}<button class="btn sm" id="sel-open">Open in Single cells</button><button class="btn sm" id="sel-tree">Family tree</button><button class="btn sm" id="sel-clear" aria-label="Clear selection">${ICON.x}</button></span></div>`;
  $('#sel-clear').onclick = () => { S.v.sel = null; loadFrame(); selInfo(); };
  const kp = $('#sel-keep'); if (kp) kp.onclick = async () => { try { await api('debris_keep', { key: S.v.sel }); afterRemoval('Marked as a cell: it will not be suggested again.'); } catch (err) { fail(err); } };
  $('#sel-open').onclick = () => openTrack(S.v.sel, false);
  $('#sel-tree').onclick = () => openTrack(S.v.sel, true);
  const a = $('#sel-rm'); if (a) a.onclick = () => handRemove('object');
  const b = $('#sel-rm-all'); if (b) b.onclick = () => handRemove('track');
  const ar = $('#sel-rm-area'); if (ar) ar.onclick = () => handRemove('patch');
  const bk = $('#sel-back'); if (bk) bk.onclick = () => handPutBack({ index: c.rid }, c.removed === 'track' ? 'Track counted again' : 'Counted again');
}

function openTrack(key, tree) {
  const e = S.st.experiment, s = e.settings;
  const w = key.split('-')[0];
  const cid = s.wells[w];
  S.sc.cond = cid && w !== s.parental_well ? cid : '_all';
  S.sc.sel = key; S.sc.pinned = true; S.sc.scrollTree = tree;
  setView('cells');
}

async function loadScatter() {
  if (S.view !== 'viewer') return;
  try {
    const d = await api(`scatter?frame=${S.v.frame}&well=${S.v.well}&field=${S.v.field}`);
    S.v.scatter = d;
    if (S.v.gg == null || !S.v.dragging) { S.v.gg = d.gate_green; S.v.gr = d.gate_red; }
    const t = num(S.st.experiment.hours[S.v.frame]);
    const cl = d.mode === 'clusters';
    $$('[data-gm]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.gm === (d.wanted === 'clusters' && !cl ? 'lines' : d.mode))));
    $('#gate-p').innerHTML = cl
      ? `Red vs green for every nucleus in this field at <span id="gate-t">${t}</span> h. <strong>Clusters</strong> (machine learning): a Gaussian mixture model fitted to all ${(d.n_fit || 0).toLocaleString()} nuclei of the experiment finds the four groups; each nucleus gets its most likely group, and the track smoothing uses how likely each group is. Shading shows where each group wins; rings enclose 95% of each group.`
      : `Red vs green for every nucleus in this field at <span id="gate-t">${t}</span> h. Drag a gate line or use the sliders; every cell is reclassified.`;
    $('#gate-sliders').hidden = cl; $('#auto-gates').hidden = cl; $('#refit').hidden = !cl;
    const info = $('#gm-info');
    info.hidden = !(cl || d.wanted === 'clusters');
    info.innerHTML = cl ? `Unsure (no group above 80%): <span class="mono">${(d.unsure || 0).toLocaleString()}</span> of ${d.n.toLocaleString()} nuclei here. <em>Fit again</em> after a new analysis or if the groups look wrong; <em>Lines</em> goes back to the hand-set gates.`
      : d.wanted === 'clusters' ? `Clusters could not be used (${esc(d.note || 'the groups did not separate')}); the gate lines are used.` : '';
    syncGateUI();
    drawScatter();
  } catch (e) { fail(e); }
}

function classify(r, g, gr, gg) { const hg = g >= gg, hr = r >= gr; return hg && !hr ? 0 : !hg && hr ? 1 : hg && hr ? 2 : 3; }

const SC = { m: { l: 46, r: 12, t: 12, b: 40 }, dom: 1.2 };
function scGeom(cv) {
  const w = cv.clientWidth, h = cv.clientHeight;
  const { l, r, t, b } = SC.m;
  return { w, h, x0: l, x1: w - r, y0: t, y1: h - b, sx: (v) => l + clamp(v, 0, SC.dom) / SC.dom * (w - r - l), sy: (v) => (h - b) - clamp(v, 0, SC.dom) / SC.dom * (h - b - t),
    ix: (px) => (px - l) / (w - r - l) * SC.dom, iy: (py) => ((h - b) - py) / (h - b - t) * SC.dom };
}

function drawScatter() {
  const cv = $('#scatter');
  if (!cv || !S.v.scatter) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = cv.clientWidth * dpr; cv.height = cv.clientHeight * dpr;
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const G = scGeom(cv);
  ctx.clearRect(0, 0, G.w, G.h);
  ctx.strokeStyle = '#3A4148'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(G.x0, G.y0); ctx.lineTo(G.x0, G.y1); ctx.lineTo(G.x1, G.y1); ctx.stroke();
  ctx.fillStyle = '#A0A8B2'; ctx.font = '10px ui-monospace, Menlo, monospace';
  ctx.textAlign = 'center';
  [0, 0.5, 1].forEach((v) => { ctx.fillText(v.toFixed(1), G.sx(v), G.y1 + 14); });
  ctx.textAlign = 'right';
  [0, 0.5, 1].forEach((v) => { ctx.fillText(v.toFixed(1), G.x0 - 6, G.sy(v) + 3); });
  ctx.fillStyle = '#C9D1DA'; ctx.font = '11px -apple-system, system-ui, sans-serif'; ctx.textAlign = 'center';
  ctx.fillText('PIP-mVenus (green), normalised', (G.x0 + G.x1) / 2, G.h - 8);
  ctx.save(); ctx.translate(13, (G.y0 + G.y1) / 2); ctx.rotate(-Math.PI / 2); ctx.fillText('mCherry-Geminin (red), normalised', 0, 0); ctx.restore();
  const d = S.v.scatter, gg = S.v.gg, gr = S.v.gr;
  const cl = d.mode === 'clusters';
  if (cl && d.regions) {  // where each group wins, as a small picture scaled up smoothly
    const n = Math.round(Math.sqrt(d.regions.length));
    const off = document.createElement('canvas'); off.width = n; off.height = n;
    const oc = off.getContext('2d'), im = oc.createImageData(n, n);
    const rgb = PH_COL.map((h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)));
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      const o = ((n - 1 - i) * n + j) * 4, c = rgb[d.regions[i * n + j]];
      im.data[o] = c[0]; im.data[o + 1] = c[1]; im.data[o + 2] = c[2]; im.data[o + 3] = 30;
    }
    oc.putImageData(im, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(off, G.sx(0), G.sy(SC.dom), G.sx(SC.dom) - G.sx(0), G.sy(0) - G.sy(SC.dom));
  }
  const counts = [0, 0, 0, 0];
  for (let i = 0; i < d.r.length; i++) {
    const k = cl ? d.raw[i] : classify(d.r[i], d.g[i], gr, gg);
    counts[k]++;
    ctx.fillStyle = PH_COL[k];
    ctx.globalAlpha = 0.8;
    ctx.beginPath(); ctx.arc(G.sx(d.g[i]), G.sy(d.r[i]), 2.4, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  if (d.floor) {
    ctx.setLineDash([2, 3]); ctx.strokeStyle = '#6B7480';
    ctx.beginPath(); ctx.moveTo(G.sx(d.floor.green), G.y0); ctx.lineTo(G.sx(d.floor.green), G.y1); ctx.moveTo(G.x0, G.sy(d.floor.red)); ctx.lineTo(G.x1, G.sy(d.floor.red)); ctx.stroke();
  }
  if (cl && d.ellipses) {
    ctx.lineWidth = 1.6;
    d.ellipses.forEach((pts, k) => {
      ctx.strokeStyle = PH_COL[k]; ctx.beginPath();
      pts.forEach(([x, y], i) => (i ? ctx.lineTo(G.sx(x), G.sy(y)) : ctx.moveTo(G.sx(x), G.sy(y))));
      ctx.closePath(); ctx.stroke();
    });
  } else {
    ctx.setLineDash([5, 4]); ctx.strokeStyle = '#E7E9EC'; ctx.lineWidth = 1.4;
    ctx.beginPath(); ctx.moveTo(G.sx(gg), G.y0); ctx.lineTo(G.sx(gg), G.y1); ctx.moveTo(G.x0, G.sy(gr)); ctx.lineTo(G.x1, G.sy(gr)); ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.font = '600 12px -apple-system, system-ui, sans-serif';
  ctx.textAlign = 'right'; ctx.fillStyle = PH_TXT[0]; ctx.fillText('G1', G.x1 - 4, G.y1 - 8);
  ctx.textAlign = 'left'; ctx.fillStyle = PH_TXT[1]; ctx.fillText('S', G.x0 + 8, G.y0 + 14);
  ctx.textAlign = 'right'; ctx.fillStyle = PH_TXT[2]; ctx.fillText('G2/M', G.x1 - 4, G.y0 + 14);
  ctx.textAlign = 'left'; ctx.fillStyle = PH_TXT[3]; ctx.fillText('Dim', G.x0 + 8, G.y1 - 8);
  // class table
  const n = d.r.length || 1;
  const names = ['G1 (green high, red low)', 'S (red, little green)', 'G2/M (both high)', 'Dim or in transition'];
  const scale = d.n / n;
  $('#stack').innerHTML = counts.map((c, k) => `<span style="flex:0 0 ${(c / n * 100).toFixed(2)}%;background:${PH_COL[k]}"></span>`).join('');
  $('#classes').innerHTML = counts.map((c, k) => `<div class="crow"><span class="dot" style="background:${PH_COL[k]}"></span><span>${names[k]}</span><span class="mono muted" style="text-align:right">${Math.round(c * scale)}</span><span class="mono" style="text-align:right">${Math.round(c / n * 100)}%</span></div>`).join('');
}

function syncGateUI() {
  const gg = $('#gg'), gr = $('#gr');
  if (!gg) return;
  gg.value = S.v.gg; gr.value = S.v.gr;
  $('#gg-l').textContent = (+S.v.gg).toFixed(3); $('#gr-l').textContent = (+S.v.gr).toFixed(3);
}

async function commitGates() {
  try {
    await api('gates', { gate_green: +S.v.gg, gate_red: +S.v.gr });
    S.st.experiment.settings.gate_green = +S.v.gg; S.st.experiment.settings.gate_red = +S.v.gr;
    S.v.ver++; markSaved();
    loadFrame();
  } catch (e) { fail(e); }
}

function setupGates() {
  const cv = $('#scatter');
  const gg = $('#gg'), gr = $('#gr');
  gg.oninput = () => { S.v.gg = +gg.value; syncGateUI(); drawScatter(); };
  gr.oninput = () => { S.v.gr = +gr.value; syncGateUI(); drawScatter(); };
  gg.onchange = commitGates; gr.onchange = commitGates;
  let drag = null;
  cv.onpointerdown = (ev) => {
    if (S.v.scatter && S.v.scatter.mode === 'clusters') return;  // no lines to drag
    const G = scGeom(cv); const rect = cv.getBoundingClientRect();
    const x = ev.clientX - rect.left, y = ev.clientY - rect.top;
    const dx = Math.abs(x - G.sx(S.v.gg)), dy = Math.abs(y - G.sy(S.v.gr));
    if (Math.min(dx, dy) > 10) return;
    drag = dx < dy ? 'g' : 'r';
    S.v.dragging = true;
    cv.setPointerCapture(ev.pointerId);
  };
  cv.onpointermove = (ev) => {
    const G = scGeom(cv); const rect = cv.getBoundingClientRect();
    const x = ev.clientX - rect.left, y = ev.clientY - rect.top;
    if (!drag) {
      if (S.v.scatter && S.v.scatter.mode === 'clusters') { cv.style.cursor = 'default'; return; }
      const near = Math.min(Math.abs(x - G.sx(S.v.gg)), Math.abs(y - G.sy(S.v.gr))) <= 10;
      cv.style.cursor = near ? (Math.abs(x - G.sx(S.v.gg)) < Math.abs(y - G.sy(S.v.gr)) ? 'ew-resize' : 'ns-resize') : 'default';
      return;
    }
    if (drag === 'g') S.v.gg = clamp(G.ix(x), 0.02, 1.2); else S.v.gr = clamp(G.iy(y), 0.02, 1.2);
    syncGateUI(); drawScatter();
  };
  cv.onpointerup = () => { if (drag) { drag = null; S.v.dragging = false; commitGates(); } };
}

// ---------------------------------------------------------------- charts
function niceStep(max) { return max > 120 ? 48 : max > 48 ? 24 : max > 24 ? 12 : 6; }

// Time ticks for any visible range (zoomed or not).
function hourTicks(h0, h1, maxN = 7) {
  const span = Math.max(h1 - h0, 1e-6);
  const st = [0.25, 0.5, 1, 2, 3, 6, 12, 24, 48, 96, 192].find((x) => span / x <= maxN - 1) || 384;
  const out = [];
  for (let x = Math.ceil(h0 / st - 1e-9) * st; x <= h1 + 1e-9; x += st) out.push(+x.toFixed(4));
  return out;
}

function visibleMax(hours, series, h0, h1, withSem = true) {
  let m = 0;
  series.forEach((se) => se.mean.forEach((v, i) => {
    if (v != null && hours[i] >= h0 - 1e-9 && hours[i] <= h1 + 1e-9) m = Math.max(m, v + (withSem && se.sem ? (se.sem[i] || 0) : 0));
  }));
  return m;
}

// Dark-theme line chart (mean ± SEM bands) for the app's own pages. Returns { svg, panels } so it
// can be hovered and zoomed (see ix.js). autoY(max) -> { ymax, yticks } rescales y to what is visible.
function lineChart({ w = 360, h = 236, hours, series, ymin = 0, ymax, yticks, yfmt = (v) => v, ylabel = '', refY = null, zoom = null, autoY = null, vfmt = null, title = '' }) {
  const l = 44, r = 10, t = 12, b = 42;
  const hmax = Math.max(1e-6, hours[hours.length - 1] || 1);
  const h0 = zoom ? zoom.h0 : 0, h1 = zoom ? zoom.h1 : hmax;
  if (autoY) ({ ymax, yticks } = autoY(visibleMax(hours, series, h0, h1)));
  const sx = (x) => l + (x - h0) / (h1 - h0) * (w - l - r);
  const sy = (y) => (h - b) - (clamp(y, ymin, ymax) - ymin) / (ymax - ymin) * (h - b - t);
  const cid = ixId();
  let s = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(ylabel)} over time" style="width:100%;height:auto;display:block"><defs><clipPath id="${cid}"><rect x="${l}" y="${t - 2}" width="${w - l - r}" height="${h - b - t + 4}"/></clipPath></defs>`;
  yticks.forEach((v) => { s += `<path d="M${l} ${sy(v).toFixed(1)}H${w - r}" stroke="${v === ymin ? '#3A4148' : '#23282D'}" stroke-width="1"/><text x="${l - 6}" y="${(sy(v) + 3).toFixed(1)}" fill="#A0A8B2" font-size="10" font-family="ui-monospace,Menlo,monospace" text-anchor="end">${yfmt(v)}</text>`; });
  hourTicks(h0, h1).forEach((x) => { s += `<text x="${sx(x).toFixed(1)}" y="${h - b + 15}" fill="#A0A8B2" font-size="10" font-family="ui-monospace,Menlo,monospace" text-anchor="middle">${x}</text>`; });
  s += `<text x="${(l + w - r) / 2}" y="${h - 6}" fill="#C9D1DA" font-size="11" text-anchor="middle">Time (h)${zoom ? ' · zoomed' : ''}</text>`;
  if (refY != null) s += `<path d="M${l} ${sy(refY).toFixed(1)}H${w - r}" stroke="#6B7480" stroke-dasharray="4 4" fill="none"/>`;
  s += `<g clip-path="url(#${cid})">`;
  series.forEach((se) => {
    const pts = [], up = [], lo = [];
    se.mean.forEach((m, i) => {
      if (m == null) return;
      const x = sx(hours[i]); const e = se.sem ? (se.sem[i] || 0) : 0;
      pts.push(`${x.toFixed(1)} ${sy(m).toFixed(1)}`); up.push(`${x.toFixed(1)} ${sy(m + e).toFixed(1)}`); lo.push(`${x.toFixed(1)} ${sy(m - e).toFixed(1)}`);
    });
    if (!pts.length) return;
    if (se.sem) s += `<path d="M${up.join('L')}L${lo.reverse().join('L')}Z" fill="${se.color}" fill-opacity="0.2"/>`;
    s += `<path d="M${pts.join('L')}" fill="none" stroke="${se.color}" stroke-width="2" stroke-linejoin="round"${se.dashed ? ' stroke-dasharray="6 4"' : ''}/>`;
  });
  s += '</g></svg>';
  const panels = [{ type: 'time', x0: l, x1: w - r, y0: t, y1: h - b, h0, h1, hFull: [0, hmax], sy, title,
    fmt: vfmt || ((v) => ixNum(v)), series: series.map((se) => ({ name: se.name || '', color: se.color, dashed: se.dashed, hours, values: se.mean, sem: se.sem })) }];
  return { svg: s, panels };
}

// Legend entries are buttons: click to hide or show a condition in every chart on the page.
function condLegend(conds) {
  const hidden = S.pop.hidden;
  return conds.map((c) => `<button type="button" class="leg-btn" data-legend="${esc(c.id)}" aria-pressed="${!hidden.has(c.id)}" title="${esc(c.wells.join(', '))} · click to ${hidden.has(c.id) ? 'show' : 'hide'}"><span class="ln" style="background:${c.dashed ? `repeating-linear-gradient(90deg,${c.color} 0 5px,transparent 5px 8px)` : c.color}"></span>${esc(c.name)} <span class="mono muted">${c.wells.length > 4 ? c.wells.length + ' wells' : esc(c.wells.join(', '))}</span></button>`).join('');
}

function popSeries(d, key) {
  return d.conditions.filter((c) => !S.pop.hidden.has(c.id) && c[key]).map((c) => ({ name: c.name, color: c.color, dashed: c.dashed, mean: c[key].mean, sem: c[key].sem }));
}

// ---------------------------------------------------------------- step 3: population
async function renderPopulation() {
  if (!hasResults()) return needResults();
  if (!S.pop.data) main.innerHTML = header(3, 'Population') + '<p class="muted">Loading…</p>';
  let d;
  try { d = await api('population'); } catch (e) { return fail(e); }
  if (S.view !== 'population') return;
  S.pop.data = d;
  S.pop.hidden = S.pop.hidden || new Set();
  if (!d.conditions.length) {
    main.innerHTML = header(3, 'Population') + excludedNote() + '<div class="empty"><h2>No conditions with wells</h2><p class="muted">Assign wells to conditions on the plate map in step 1.</p></div>';
    return;
  }
  const scConds = ownConditions();
  if (!S.pop.scond || !scConds.find((c) => c.id === S.pop.scond)) S.pop.scond = scConds.length ? scConds[0].id : null;
  const panels = ['G1', 'S', 'G2M', 'Colourless'].map((p, i) => `<figure style="margin:0;display:flex;flex-direction:column;gap:8px">
      <figcaption style="display:flex;align-items:center;gap:8px;font-weight:600"><span class="dot" style="background:${PH_COL[i]}"></span>${PH_LABEL[i]}<span class="small muted" style="font-weight:400">% of cells</span></figcaption>
      ${ixChart((z) => lineChart({ w: 300, h: 214, hours: d.hours, series: popSeries(d, p), ymin: 0, ymax: 100, yticks: [0, 25, 50, 75, 100], ylabel: '% ' + PH_LABEL[i], zoom: z, vfmt: (v) => ixNum(v, 1) + '%', title: PH_LABEL[i] }), { group: 'pop' })}</figure>`).join('');
  const linked = (S.st.experiment.linked || []).filter((l) => l.ok);
  const metrics = [['count_norm', 'Cell number (× t0)'], ['total', 'Nuclei'], ['confluence', 'Confluence']];
  const nF = d.hours.length;
  const tps = scatterTps();  // chosen on the Figures page, or four evenly spaced
  const box = S.pop.colStyle === 'box';
  main.innerHTML = header(3, 'Population', `<div class="legend" role="group" aria-label="Conditions (click to hide or show)">${condLegend(d.conditions)}<span class="muted">Mean ± SEM across wells</span></div>`)
    + excludedNote()
    + (S.st.experiment.mask_stale ? `<div class="info">${ICON.info}<span>Confluence and colonies come from masks made with ${S.st.experiment.settings.conf_sensitivity === 0.5 && S.st.experiment.settings.conf_bridge_um == null && !S.st.experiment.settings.conf_adjust_um ? 'the earlier confluence method' : 'other confluence settings'}. <button class="link" id="go-conf">Check and redraw them in Segment &amp; gate</button> (nuclei and tracks are kept).</span></div>` : '')
    + (linked.length ? `<div class="info">${ICON.info}<span>Includes ${linked.length} other experiment${linked.length === 1 ? '' : 's'} (${linked.map((l) => esc(l.name)).join(', ')}); conditions with the same name are pooled, wells are the replicates. <button class="link" id="go-fig">Change on the Figures page</button></span></div>` : '')
    + `<p class="small muted">Charts are interactive: hover for values, drag across a time range to zoom (all charts on this page follow), pinch to zoom, double-click to reset. Click a condition above to hide or show it.</p>`
    + `<section class="card" aria-labelledby="frac-h"><div class="card-head"><div><h2 id="frac-h">Phase fractions over time</h2><p>Each well is summarised first; bands are the SEM across wells. Phase calls are smoothed per track; Colourless = neither reporter on (mostly just after division).</p></div></div>
       <div class="grid4">${panels}</div></section>
     <section class="card" aria-labelledby="col-h"><div class="card-head"><div><h2 id="col-h">Colonies</h2><p>From the confluence mask (phase contrast, every cell): touching cells form one colony, objects smaller than ${num(S.st.experiment.settings.min_object_um2)} µm² are ignored as debris (change it in step 2). ${box ? 'Box plots: one dot per image for colony number; a sample of colonies for area.' : 'Mean ± SEM across wells.'}</p></div>
         <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:flex-end">
           <div class="seg" role="group" aria-label="Plot style"><button type="button" data-pcol="lines" aria-pressed="${!box}">Lines</button><button type="button" data-pcol="box" aria-pressed="${box}">Box plots</button></div>
           ${box ? `<label class="small muted" style="display:inline-flex;align-items:center;gap:6px">Every <select class="input" id="pcol-every" style="height:34px">${[['', 'Auto'], ['1', '1 h'], ['2', '2 h'], ['3', '3 h'], ['6', '6 h'], ['12', '12 h'], ['24', '24 h'], ['48', '48 h']].map(([v, n]) => `<option value="${v}" ${String(S.fig.every || '') === v ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
           <label class="chip"><input type="checkbox" id="pcol-log" ${S.fig.log ? 'checked' : ''}>Log scale (area)</label>` : ''}</div></div>
       <div class="grid2">
         <figure style="margin:0;display:flex;flex-direction:column;gap:8px"><figcaption style="font-weight:600">Colony number <span class="small muted" style="font-weight:400">per image</span></figcaption><div id="col-a">${box ? '<p class="muted small">Loading…</p>' : colonyChart(d, 'colonies')}</div></figure>
         <figure style="margin:0;display:flex;flex-direction:column;gap:8px"><figcaption style="font-weight:600">${box ? 'Colony area' : 'Average colony area'} <span class="small muted" style="font-weight:400">µm²</span></figcaption><div id="col-b">${box ? '<p class="muted small">Loading…</p>' : colonyChart(d, 'colony_area')}</div></figure>
       </div></section>
     <div class="grid2" style="align-items:stretch">
       <section class="card" aria-labelledby="cnt-h"><div class="card-head"><div><h2 id="cnt-h">Growth</h2><p id="cnt-sub"></p></div>
         <div class="seg" role="group" aria-label="Metric">${metrics.map(([k, n]) => `<button type="button" data-metric="${k}" aria-pressed="${S.pop.metric === k}">${n}</button>`).join('')}</div></div>
         <div id="cnt-chart"></div></section>
       <section class="card" aria-labelledby="sc-h"><div class="card-head"><div><h2 id="sc-h">Red vs green at selected timepoints</h2><p>FUCCI-style plots with the gates from step 2. Choose the time points on the Figures page.</p></div>
         <div class="seg" role="group" aria-label="Condition">${scConds.map((c) => `<button type="button" data-scond="${c.id}" aria-pressed="${S.pop.scond === c.id}"><span class="dot" style="background:${c.color}"></span>${esc(c.name)}</button>`).join('')}</div></div>
         <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px">${tps.map((f, i) => `<figure style="margin:0;padding:10px;border-radius:8px;background:var(--well);display:flex;flex-direction:column;gap:6px">
           <figcaption style="display:flex;justify-content:space-between;font-size:13px"><strong>${num(d.hours[f])} h</strong><span class="mono muted" id="scn-${i}"></span></figcaption>
           <canvas id="sc-${i}" data-frame="${f}" style="width:100%;aspect-ratio:1.1"></canvas><div class="mono small" id="scp-${i}"></div></figure>`).join('')}</div></section>
     </div>
     ${exportCard()}`;
  drawCount();
  if (box) drawColonyBoxes();
  $$('[data-metric]').forEach((b) => b.onclick = () => { S.pop.metric = b.dataset.metric; $$('[data-metric]').forEach((x) => x.setAttribute('aria-pressed', x === b)); drawCount(); });
  $$('[data-scond]').forEach((b) => b.onclick = () => { S.pop.scond = b.dataset.scond; $$('[data-scond]').forEach((x) => x.setAttribute('aria-pressed', x === b)); drawSmallScatters(tps); });
  $$('[data-legend]').forEach((b) => b.onclick = () => { const id = b.dataset.legend; if (S.pop.hidden.has(id)) S.pop.hidden.delete(id); else S.pop.hidden.add(id); renderPopulation(); });
  $$('[data-pcol]').forEach((b) => b.onclick = () => { S.pop.colStyle = b.dataset.pcol; renderPopulation(); });
  const pe = $('#pcol-every'); if (pe) pe.onchange = () => { S.fig.every = pe.value ? parseFloat(pe.value) : null; S.pop.dist = null; drawColonyBoxes(); };
  const pl = $('#pcol-log'); if (pl) pl.onchange = () => { S.fig.log = pl.checked; drawColonyBoxes(); };
  drawSmallScatters(tps);
  bindExport();
  const gf = $('#go-fig'); if (gf) gf.onclick = () => setView('figures');
  const gc = $('#go-conf'); if (gc) gc.onclick = () => { S.v.layers.add('confluence'); setView('viewer'); };
}

async function drawColonyBoxes() {
  const want = S.fig.every || null;
  if (!S.pop.dist || S.pop.distEvery !== want) {
    try { S.pop.dist = await api('colony_dist' + (want ? `?every=${want}` : '')); S.pop.distEvery = want; } catch (e) { return fail(e); }
  }
  const dist = S.pop.dist;
  const vis = new Set(S.pop.data.conditions.filter((c) => !S.pop.hidden.has(c.id)).map((c) => c.id));
  const conds = dist.conditions.filter((c) => vis.has(c.id));
  const a = $('#col-a'), b = $('#col-b');
  if (!a || !b) return;
  if (!conds.some((c) => c.counts.some((x) => x.stats))) { a.innerHTML = b.innerHTML = '<p class="muted small">No colony measurements yet.</p>'; return; }
  a.innerHTML = ixChart(() => colonyBoxChart(dist, conds, 'counts', false));
  b.innerHTML = ixChart(() => colonyBoxChart(dist, conds, 'areas', S.fig.log));
}

function ownConditions() {
  const e = S.st.experiment, s = e.settings;
  const ex = new Set((s.excluded || []).filter((x) => !x.includes('_')));
  return s.conditions.filter((c) => Object.entries(s.wells).some(([w, id]) => id === c.id && e.summary.wells.includes(w) && w !== s.parental_well && !ex.has(w)));
}

function drawCount() {
  const d = S.pop.data, m = S.pop.metric;
  let fmt = (v) => v, sub, ref = null, vfmt;
  let autoY;
  if (m === 'count_norm') {
    autoY = (max) => { const ymax = Math.max(1.5, Math.ceil(max * 2) / 2); const st = ymax > 4 ? 1 : 0.5; const yt = []; for (let v = 0; v <= ymax + 1e-6; v += st) yt.push(+v.toFixed(2)); return { ymax, yticks: yt }; };
    sub = 'Segmented nuclei per well, as a fold of the first frame. The dashed line is the start.'; ref = 1; vfmt = (v) => ixNum(v, 2) + '×';
  } else if (m === 'total') {
    autoY = (max) => { const ymax = Math.max(10, Math.ceil(max / 50) * 50); return { ymax, yticks: [0, ymax / 4, ymax / 2, 3 * ymax / 4, ymax].map(Math.round) }; };
    sub = 'Segmented nuclei per well (all fields).'; vfmt = (v) => ixNum(v, 0);
  } else {
    autoY = (max) => { const ymax = Math.min(100, Math.max(10, Math.ceil(max / 10) * 10)); return { ymax, yticks: [0, ymax / 4, ymax / 2, 3 * ymax / 4, ymax].map((v) => Math.round(v)) }; };
    fmt = (v) => v + '%'; sub = 'Phase-contrast confluence (every cell, debris left out), mean of fields per well.'; vfmt = (v) => ixNum(v, 1) + '%';
  }
  $('#cnt-sub').textContent = sub;
  $('#cnt-chart').innerHTML = ixChart((z) => lineChart({ w: 520, h: 300, hours: d.hours, series: popSeries(d, m), ymin: 0, yfmt: fmt, refY: ref, ylabel: sub, zoom: z, autoY, vfmt }), { group: 'pop' });
}

function niceTicks(max, n = 4) {
  const raw = Math.max(max, 1e-9) / n;
  const p = 10 ** Math.floor(Math.log10(raw));
  const st = [1, 2, 2.5, 5, 10].map((m) => m * p).find((v) => v >= raw);
  const ymax = Math.max(st, Math.ceil(max / st - 1e-9) * st);
  const t = []; for (let v = 0; v <= ymax + 1e-9; v += st) t.push(+v.toFixed(6));
  return { ymax, ticks: t };
}

function colonyChart(d, key) {
  const series = popSeries(d, key);
  if (!series.some((se) => se.mean.some((v) => v != null))) return '<p class="muted small">No colony measurements yet. Open the experiment again (they are measured automatically) or re-run the analysis.</p>';
  const area = key === 'colony_area';
  const fmt = area ? (v) => (v >= 10000 ? (v / 1000).toFixed(0) + 'k' : v >= 1000 ? (v / 1000).toFixed(1).replace(/\.0$/, '') + 'k' : String(v)) : (v) => String(v);
  return ixChart((z) => lineChart({ w: 520, h: 280, hours: d.hours, series, ymin: 0, yfmt: fmt, zoom: z, ylabel: area ? 'Mean colony area (µm²)' : 'Colonies per image',
    autoY: (max) => { const r = niceTicks(Math.max(max, 1e-6)); return { ymax: r.ymax, yticks: r.ticks }; },
    vfmt: area ? (v) => Math.round(v).toLocaleString() + ' µm²' : (v) => ixNum(v, 1) }), { group: 'pop' });
}

async function drawSmallScatters(tps) {
  for (let i = 0; i < tps.length; i++) {
    const cv = $('#sc-' + i);
    if (!cv) return;
    let d;
    try { d = await api(`scatter?frame=${tps[i]}${S.pop.scond ? '&condition=' + S.pop.scond : ''}`); } catch (e) { continue; }
    const dpr = window.devicePixelRatio || 1;
    cv.width = cv.clientWidth * dpr; cv.height = cv.clientHeight * dpr;
    const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = cv.clientWidth, h = cv.clientHeight, l = 8, b = 8, dom = 1.2;
    const sx = (v) => l + clamp(v, 0, dom) / dom * (w - l - 4), sy = (v) => (h - b) - clamp(v, 0, dom) / dom * (h - b - 4);
    ctx.strokeStyle = '#3A4148'; ctx.beginPath(); ctx.moveTo(l, 4); ctx.lineTo(l, h - b); ctx.lineTo(w - 4, h - b); ctx.stroke();
    const cnt = [0, 0, 0, 0];
    for (let k = 0; k < d.r.length; k++) {
      const c = d.raw[k]; cnt[c]++;
      ctx.fillStyle = PH_COL[c]; ctx.globalAlpha = 0.75;
      ctx.beginPath(); ctx.arc(sx(d.g[k]), sy(d.r[k]), 1.8, 0, 7); ctx.fill();
    }
    ctx.globalAlpha = 1;
    if (d.mode === 'clusters' && d.ellipses) {
      ctx.lineWidth = 1.2;
      d.ellipses.forEach((pts, k) => { ctx.strokeStyle = PH_COL[k]; ctx.beginPath(); pts.forEach(([x, y], j) => (j ? ctx.lineTo(sx(x), sy(y)) : ctx.moveTo(sx(x), sy(y)))); ctx.closePath(); ctx.stroke(); });
    } else {
      ctx.setLineDash([3, 3]); ctx.strokeStyle = '#E7E9EC';
      ctx.beginPath(); ctx.moveTo(sx(d.gate_green), 4); ctx.lineTo(sx(d.gate_green), h - b); ctx.moveTo(l, sy(d.gate_red)); ctx.lineTo(w - 4, sy(d.gate_red)); ctx.stroke(); ctx.setLineDash([]);
    }
    const n = d.r.length || 1;
    $('#scn-' + i).textContent = 'n = ' + d.n;
    $('#scp-' + i).innerHTML = [0, 1, 2].map((k) => `<span style="color:${PH_TXT[k]};margin-right:10px">${GATE_LABEL[k]} ${Math.round(cnt[k] / n * 100)}%</span>`).join('');
  }
}

function exportCard() {
  return `<section class="card" aria-labelledby="exp-h" style="flex-direction:row;flex-wrap:wrap;align-items:center;justify-content:space-between">
    <div style="flex:1 1 320px"><h2 id="exp-h">Export</h2><p class="small muted" style="margin-top:4px">Prism tables (one column per well, grouped by condition), per-cell and per-track tables, and the settings and software versions used. Run statistics on well means, never on individual cells.</p></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn" id="btn-export-figs">${ICON.down} Export all graphs &amp; figures</button><button class="btn primary" id="btn-export">${ICON.down} Export all tables</button></div></section>`;
}

function bindExport() {
  const ef = $('#btn-export-figs');
  if (ef) ef.onclick = () => exportAll(ef);
  const b = $('#btn-export');
  if (!b) return;
  b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await api('export', {});
      toast('Exported to “' + r.path.split('/').slice(-3).join('/') + '”.', { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 });
    } catch (e) { fail(e); }
    b.disabled = false;
  };
}

// ---------------------------------------------------------------- step 4: single cells
async function renderCells() {
  if (!hasResults()) return needResults();
  const e = S.st.experiment, s = e.settings;
  const conds = s.conditions.filter((c) => Object.entries(s.wells).some(([w, id]) => id === c.id && e.summary.wells.includes(w) && w !== s.parental_well));
  if (!S.sc.cond || (S.sc.cond !== '_all' && !conds.find((c) => c.id === S.sc.cond))) S.sc.cond = conds.length ? conds[0].id : '_all';
  const segBtns = conds.map((c) => `<button type="button" data-cond="${c.id}" aria-pressed="${S.sc.cond === c.id}"><span class="dot" style="background:${c.color}"></span>${esc(c.name)}</button>`).join('')
    + `<button type="button" data-cond="_all" aria-pressed="${S.sc.cond === '_all'}">All wells</button>`;
  main.innerHTML = header(4, 'Single cells', `<div class="seg" role="group" aria-label="Condition">${segBtns}</div>`)
    + `<div class="row-wrap">
      <section class="card tight" style="flex:3 1 520px" aria-labelledby="hm-h">
        <div class="card-head"><div><h2 id="hm-h">Track heatmap</h2><p>One row per track, coloured by phase call. Both daughters are followed after every division. Click a row to inspect it.</p></div>
          <div style="display:flex;flex-direction:column;gap:4px"><label for="sort" class="small muted">Sort by</label>
          <select id="sort" class="input" style="height:36px"><option value="division" ${S.sc.sort === 'division' ? 'selected' : ''}>Time of first division</option><option value="g1" ${S.sc.sort === 'g1' ? 'selected' : ''}>Time in G1</option><option value="start" ${S.sc.sort === 'start' ? 'selected' : ''}>Start time</option></select></div></div>
        <div class="legend">${[0, 1, 2, 3].map((k) => `<span><span class="sw" style="background:${PH_COL[k]}"></span>${PH_LABEL[k]}</span>`).join('')}<span class="muted" id="hm-count"></span></div>
        <div class="heat-scroll" id="hm-wrap"><canvas id="heat"></canvas></div>
        <div style="display:flex;justify-content:space-between;font-family:var(--mono);font-size:11px;color:var(--muted)" id="hm-axis"></div>
      </section>
      <section class="card tight" style="flex:2 1 380px" id="cell-panel" aria-live="polite"><p class="muted">Select a track.</p></section>
    </div>
    <section class="card tight" aria-labelledby="tree-h" id="tree-card">
      <div class="card-head"><div><h2 id="tree-h">Family tree</h2><p id="tree-sub">The selected cell's lineage: its oldest tracked ancestor at the top, every division as a fork into two daughters. Bars are coloured by phase over time. Click a cell to inspect it.</p></div>
        <div class="legend">${[0, 1, 2, 3].map((k) => `<span><span class="sw" style="background:${PH_COL[k]}"></span>${PH_LABEL[k]}</span>`).join('')}<span><span class="sw" style="background:#F7DFA0"></span>Parentage uncertain</span></div></div>
      <div class="tree-wrap" id="tree-wrap"><p class="muted" style="padding:14px">Select a track.</p></div>
    </section>
    <section class="card" aria-labelledby="dur-h"><div class="card-head"><div><h2 id="dur-h">Phase durations by condition</h2><p id="dur-sub">One dot per cell per phase, fully observed phases only; bars are medians.</p></div></div>
      <div id="dur-chart"><p class="muted">Loading…</p></div><div class="stats" id="dur-stats"></div></section>
    ${exportCard()}`;
  $$('[data-cond]').forEach((b) => b.onclick = () => { S.sc.cond = b.dataset.cond; S.sc.sel = null; S.sc.pinned = false; renderCells(); });
  $('#sort').onchange = (ev) => { S.sc.sort = ev.target.value; loadHeatmap(); };
  bindExport();
  loadHeatmap();
  loadDurations();
}

async function loadHeatmap() {
  const q = S.sc.cond === '_all' ? '' : `condition=${S.sc.cond}&`;
  let d;
  try { d = await api(`tracks?${q}sort=${S.sc.sort}`); } catch (e) { return fail(e); }
  S.sc.data = d;
  $('#hm-count').textContent = d.total > d.rows.length ? `Showing ${d.rows.length} of ${d.total} tracks (3+ frames)` : `${d.total} tracks (3+ frames)`;
  const xmax = d.hours[d.hours.length - 1] || 0, st = niceStep(xmax);
  const ticks = []; for (let x = 0; x <= xmax + 1e-6; x += st) ticks.push(x);
  $('#hm-axis').innerHTML = ticks.map((x) => `<span>${x}${x === ticks[ticks.length - 1] ? ' h' : ''}</span>`).join('');
  if (!S.sc.sel || (!S.sc.pinned && !d.rows.find((r) => r.key === S.sc.sel))) {
    const pick = d.rows.find((r) => r.parent && r.fate === 'Divided') || d.rows[0];
    S.sc.sel = pick ? pick.key : null;
  }
  drawHeat();
  if (S.sc.sel) loadTrack(S.sc.sel);
  else $('#cell-panel').innerHTML = '<p class="muted">No tracks with 3 or more frames in this condition.</p>';
}

function drawHeat() {
  const d = S.sc.data, cv = $('#heat');
  if (!cv || !d) return;
  const rows = d.rows, nF = d.n_frames;
  const rowH = rows.length <= 60 ? 14 : 10;
  const w = $('#hm-wrap').clientWidth;
  const h = Math.max(rowH, rows.length * rowH);
  const dpr = window.devicePixelRatio || 1;
  cv.style.width = w + 'px'; cv.style.height = h + 'px';
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const cw = w / nF;
  rows.forEach((r, i) => {
    const y = i * rowH;
    ctx.globalAlpha = r.excluded ? 0.25 : 1;
    for (let f = 0; f < nF; f++) {
      const st = r.states[f];
      if (st < 0) continue;
      ctx.fillStyle = PH_COL[st];
      ctx.fillRect(f * cw, y + 1, Math.ceil(cw), rowH - 2);
    }
    ctx.globalAlpha = 1;
    if (r.low_conf) { ctx.fillStyle = '#F7DFA0'; ctx.fillRect(0, y + 1, 2, rowH - 2); }
    if (r.key === S.sc.sel) { ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = 1.5; ctx.strokeRect(0.75, y + 0.75, w - 1.5, rowH - 1.5); }
  });
  let tip = document.querySelector('.tooltip');
  if (!tip) { tip = document.createElement('div'); tip.className = 'tooltip'; tip.style.display = 'none'; document.body.appendChild(tip); }
  cv.onmousemove = (ev) => {
    const rect = cv.getBoundingClientRect();
    const i = Math.floor((ev.clientY - rect.top) / rowH);
    const r = rows[i];
    if (!r) { tip.style.display = 'none'; return; }
    const f = Math.floor((ev.clientX - rect.left) / cw);
    tip.textContent = `${r.label} · ${r.fate} · ${num(d.hours[f])} h${r.low_conf ? ' · parentage uncertain' : ''}`;
    tip.style.display = 'block'; tip.style.left = (ev.clientX + 12) + 'px'; tip.style.top = (ev.clientY + 12) + 'px';
  };
  cv.onmouseleave = () => { tip.style.display = 'none'; };
  cv.onclick = (ev) => {
    const rect = cv.getBoundingClientRect();
    const r = rows[Math.floor((ev.clientY - rect.top) / rowH)];
    if (r) { S.sc.sel = r.key; S.sc.pinned = false; drawHeat(); loadTrack(r.key); }
  };
}

// One cell's red and green over time, shaded by phase; hover for values, drag to zoom.
function traceChart(d, zoom) {
  const e = S.st.experiment;
  const hours = e.hours, hmax = hours[hours.length - 1] || 1;
  const h0 = zoom ? zoom.h0 : 0, h1 = zoom ? zoom.h1 : hmax;
  const W = 520, H = 210, l = 36, r = 10, t = 10, b = 36;
  const sx = (x) => l + (x - h0) / (h1 - h0) * (W - l - r), sy = (v) => (H - b) - clamp(v, 0, 1.2) / 1.2 * (H - b - t);
  const cid = ixId();
  let shade = '';
  for (const sg of d.durations.segments) {
    const ph = PH.indexOf(sg.phase);
    const x0 = sx(hours[sg.start] - e.settings.interval_min / 120), x1 = sx(hours[sg.end] + e.settings.interval_min / 120);
    shade += `<rect x="${x0.toFixed(1)}" y="${t}" width="${Math.max(1, x1 - x0).toFixed(1)}" height="${H - b - t}" fill="${PH_COL[ph]}" fill-opacity="0.16"/>`;
  }
  const th = d.frames.map((f) => hours[f]);
  const lg = th.map((x, i) => `${sx(x).toFixed(1)} ${sy(d.g[i]).toFixed(1)}`).join('L');
  const lr = th.map((x, i) => `${sx(x).toFixed(1)} ${sy(d.r[i]).toFixed(1)}`).join('L');
  const xt = hourTicks(h0, h1).map((x) => `<text x="${sx(x).toFixed(1)}" y="${H - b + 14}" fill="#A0A8B2" font-size="10" font-family="ui-monospace,Menlo,monospace" text-anchor="middle">${x}</text>`).join('');
  const svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Green and red intensity over time with phase shading" style="width:100%;height:auto;display:block;background:#0F1215;border-radius:8px">
    <defs><clipPath id="${cid}"><rect x="${l}" y="${t}" width="${W - l - r}" height="${H - b - t}"/></clipPath></defs>
    <path d="M${l} ${sy(0)}H${W - r}" stroke="#3A4148"/><path d="M${l} ${sy(0.5).toFixed(1)}H${W - r}M${l} ${sy(1).toFixed(1)}H${W - r}" stroke="#23282D"/>
    <text x="${l - 6}" y="${sy(0) + 3}" fill="#A0A8B2" font-size="10" text-anchor="end">0</text><text x="${l - 6}" y="${(sy(1) + 3).toFixed(1)}" fill="#A0A8B2" font-size="10" text-anchor="end">1.0</text>
    ${xt}<text x="${(l + W - r) / 2}" y="${H - 6}" fill="#C9D1DA" font-size="11" text-anchor="middle">Time (h)${zoom ? ' · zoomed' : ''}</text>
    <g clip-path="url(#${cid})">${shade}<path d="M${lg}" fill="none" stroke="#5FD487" stroke-width="2" stroke-linejoin="round"/><path d="M${lr}" fill="none" stroke="#F07C99" stroke-width="2" stroke-linejoin="round"/></g></svg>`;
  const calls = (d.call || d.phase).map((p) => p);
  return { svg, panels: [{ type: 'time', x0: l, x1: W - r, y0: t, y1: H - b, h0, h1, hFull: [0, hmax], sy, fmt: (v) => ixNum(v, 2),
    series: [{ name: 'PIP-mVenus (green)', color: '#5FD487', hours: th, values: d.g }, { name: 'mCherry-Geminin (red)', color: '#F07C99', hours: th, values: d.r },
      { name: 'Phase', color: '#8A929B', hours: th, values: calls, noDot: true, fmt: (p) => PH_LABEL[p] || '–' }] }] };
}

async function loadTrack(key) {
  const panel = $('#cell-panel');
  let d;
  try { d = await api('track?key=' + encodeURIComponent(key)); } catch (e) { return fail(e); }
  const e = S.st.experiment;
  const hours = e.hours, xmax = hours[hours.length - 1] || 1;
  const label = `${d.well}·${d.field}·${d.tid}`;
  const lineage = d.parent ? `daughter of <button class="link" data-goto="${esc(d.parent)}">${esc(d.parent.replace(/-/g, '·'))}</button>, born at ${num(hours[d.start])} h` : (d.start === 0 ? 'present at the first frame' : `appeared at ${num(hours[d.start])} h`);
  const kids = d.children.length ? ` · daughters ${d.children.map((c) => `<button class="link" data-goto="${esc(c)}">${esc(c.replace(/-/g, '·'))}</button>`).join(', ')}` : '';
  const flags = d.flags.map((f) => `<span class="flag ${f.startsWith('Low') ? 'amber' : ''}">${esc(f)}</span>`).join('');
  // montage labels
  const idx = Object.fromEntries(d.frames.map((f, i) => [f, i]));
  const mcols = d.montage_frames.length || 1;
  const calls = d.montage_frames.map((f) => { const p = (d.call || d.phase)[idx[f]]; return `<div><div style="color:${PH_TXT[p]};font-weight:600">${PH_LABEL[p]}</div><div class="mono muted" style="font-size:10px">${num(hours[f])}h</div></div>`; }).join('');
  const traces = ixChart((z) => traceChart(d, z), { group: 'trace' });
  const prec = num(d.precision_h);
  const durRows = d.durations.segments.map((sg) => `<tr><td><span class="dot" style="background:${PH_COL[PH.indexOf(sg.phase)]};margin-right:8px"></span>${PH_LABEL[PH.indexOf(sg.phase)]} <span class="muted small">${num(hours[sg.start])}–${num(hours[sg.end])} h</span></td><td style="color:${sg.observed ? 'var(--text)' : 'var(--muted)'}">${sg.observed ? `${num(sg.hours)} h ± ${prec} h` : 'censored'}</td></tr>`).join('')
    + `<tr><td><strong>Full cycle</strong></td><td style="color:${d.durations.cycle_h != null ? 'var(--text)' : 'var(--muted)'}">${d.durations.cycle_h != null ? `${num(d.durations.cycle_h)} h ± ${prec} h` : 'needs birth and division in the movie'}</td></tr>`;
  panel.innerHTML = `<div style="display:flex;flex-direction:column;gap:8px">
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:8px"><h2 style="font-size:18px">Track <span class="mono">${esc(label)}</span></h2><span class="fate">${esc(d.fate)}</span></div>
      <span class="small muted">${esc(d.well)} · field ${d.field} · ${esc(d.condition)} · ${lineage}${kids}</span>
      <div style="display:flex;flex-wrap:wrap;gap:6px">${flags}</div></div>
    <div style="display:flex;flex-direction:column;gap:6px"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><h3>Image montage</h3><button type="button" class="btn sm" id="mont-exp-btn" aria-expanded="${!!S.sc.mexpOpen}" aria-controls="mont-exp">${ICON.down} Export…</button></div>
      <div class="exp-panel" id="mont-exp" style="margin-top:0" hidden></div>
      <div class="mont-grid"><div class="mont-labels"><span>Red</span><span>Green</span><span>Phase</span><span>Merge</span></div><img class="montage" src="/api/montage?key=${encodeURIComponent(d.key)}" alt="Image montage of this cell over time"></div>
      <div class="mont-grid"><span class="small muted">Call</span><div class="calls" style="grid-template-columns:repeat(${mcols},minmax(0,1fr))">${calls}</div></div></div>
    <figure style="margin:0;display:flex;flex-direction:column;gap:6px"><figcaption class="legend"><strong style="font-size:13px;color:var(--text)">Traces</strong><span><span class="ln" style="background:#5FD487"></span>PIP-mVenus</span><span><span class="ln" style="background:#F07C99"></span>mCherry-Geminin</span><span class="muted">Shading = phase call</span><button type="button" class="btn sm" id="tr-save" style="margin-left:auto" title="PNG or TIFF: choose on the Figures page">${ICON.down} Save ${figFilesLabel()}</button></figcaption>${traces}</figure>
    <div><h3 style="margin-bottom:4px">Phase durations</h3><table class="dur">${durRows}</table></div>
    <div style="display:flex;flex-wrap:wrap;gap:8px">
      <button class="btn" id="tr-exclude">${d.excluded ? 'Include track' : 'Exclude track'}</button>
      <button class="btn" id="tr-view">Show in viewer</button>
      <button class="btn ${d.reviewed ? '' : 'primary'}" id="tr-rev" style="margin-left:auto">${d.reviewed ? 'Reviewed ✓' : 'Mark reviewed'}</button></div>`;
  $$('[data-goto]', panel).forEach((b) => b.onclick = () => { S.sc.sel = b.dataset.goto; S.sc.pinned = true; drawHeat(); loadTrack(b.dataset.goto); });
  $('#tr-exclude').onclick = async () => { try { await api('track_flag', { key: d.key, excluded: !d.excluded }); toast(d.excluded ? 'Track included again.' : 'Track excluded from all results.'); loadHeatmap(); loadDurations(); } catch (er) { fail(er); } };
  $('#tr-rev').onclick = async () => { try { await api('track_flag', { key: d.key, reviewed: !d.reviewed }); loadTrack(d.key); } catch (er) { fail(er); } };
  $('#tr-view').onclick = () => { S.v.well = d.well; S.v.field = d.field; S.v.frame = d.frames[0]; S.v.sel = d.key; setView('viewer'); };
  $('#mont-exp-btn').onclick = () => { S.sc.mexpOpen = !S.sc.mexpOpen; $('#mont-exp-btn').setAttribute('aria-expanded', String(S.sc.mexpOpen)); renderMontageExport(d); };
  renderMontageExport(d);
  $('#tr-save').onclick = async (ev) => {
    const b = ev.currentTarget;
    b.disabled = true;
    try {
      const r = await saveSVG(`Track ${d.well}-${d.field}-${d.tid} traces`, traceFigure(d, IX.zoom.trace || null));
      toast(`Saved the traces (${figFilesLabel()}).`, { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 });
    } catch (er) { fail(er); }
    b.disabled = false;
  };
  loadTree(d.key);
}

const MONT_ROW_NAMES = { red: 'mCherry-Geminin', green: 'PIP-mVenus', phase: 'Phase', merge: 'Merge' };

// Options for saving the track card's montage for a paper or a talk (annotate.track_montage).
function renderMontageExport(d) {
  const box = $('#mont-exp');
  if (!box) return;
  box.hidden = !S.sc.mexpOpen;
  if (!S.sc.mexpOpen) return;
  const o = S.sc.mexp || (S.sc.mexp = { fmt: 'png', scale: 4, n: 8, rows: ['red', 'green', 'phase', 'merge'], times: true, calls: true, title: true, bar: true, text: 'medium' });
  const e = S.st.experiment;
  const side = 2 * Math.floor(Math.max(12, (e.derived.nucleus_px || 20) * 1.6));  // as annotate.track_montage
  const tile = side * o.scale;
  const seg = (name, items) => `<div class="seg" role="group" aria-label="${name}">${items.map(([v, label, title]) => `<button type="button" data-mxo="${name}" data-v="${v}" aria-pressed="${String(o[name]) === String(v)}" ${title ? `title="${title}"` : ''}>${label}</button>`).join('')}</div>`;
  box.innerHTML = `<div class="exp-grid">
    <div class="exp-row"><span class="exp-l">Format</span>${seg('fmt', [['png', 'PNG', 'For slides and posters'], ['tif', 'TIFF', 'What most journals ask for'], ['svg', 'SVG', 'Editable in Illustrator, Inkscape or Affinity: the pictures are unchanged and every label is real text']])}</div>
    <div class="exp-row"><span class="exp-l">Size</span>${seg('scale', [[2, '2×'], [4, '4×'], [8, '8×']])}<span class="small muted">Each picture ${tile} × ${tile} px (${side} camera pixels, ${num(side * e.settings.pixel_um)} µm across), ${(tile / 300 * 2.54).toFixed(1)} cm at 300 dpi. Pixels are repeated, never smoothed.</span></div>
    <div class="exp-row"><label class="exp-l" for="mx-n">Time points</label><select class="input" id="mx-n" style="height:36px;flex:0 1 120px">${[4, 6, 8, 10, 12, 16, 24].map((v) => `<option value="${v}" ${o.n === v ? 'selected' : ''}>${v}</option>`).join('')}</select><span class="small muted">evenly spaced along this cell, from ${num(e.hours[d.start])} to ${num(e.hours[d.end])} h</span></div>
    <div class="exp-row"><span class="exp-l">Rows</span>${['red', 'green', 'phase', 'merge'].map((k) => `<label class="chip"><input type="checkbox" data-mxr="${k}" ${o.rows.includes(k) ? 'checked' : ''}>${MONT_ROW_NAMES[k]}</label>`).join('')}</div>
    <div class="exp-row"><span class="exp-l">Add</span>
      <label class="chip"><input type="checkbox" data-mxc="times" ${o.times ? 'checked' : ''}>Time</label>
      <label class="chip"><input type="checkbox" data-mxc="calls" ${o.calls ? 'checked' : ''}>Phase call</label>
      <label class="chip"><input type="checkbox" data-mxc="title" ${o.title ? 'checked' : ''}>Title</label>
      <label class="chip"><input type="checkbox" data-mxc="bar" ${o.bar ? 'checked' : ''}>Scale bar</label>
      <label class="small muted" for="mx-text" style="margin-left:8px">Text size</label><select class="input" id="mx-text" style="height:36px;flex:0 1 130px">${['small', 'medium', 'large'].map((v) => `<option value="${v}" ${o.text === v ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
    <div class="exp-row" style="justify-content:flex-end"><span class="small muted" style="margin-right:auto">Saved in the experiment folder, under Figures › Images.</span><button type="button" class="btn primary" id="mx-go">Export</button></div>
  </div>`;
  $$('[data-mxo]', box).forEach((b) => b.onclick = () => { const k = b.dataset.mxo; o[k] = k === 'scale' ? +b.dataset.v : b.dataset.v; renderMontageExport(d); });
  $$('[data-mxc]', box).forEach((c) => c.onchange = () => { o[c.dataset.mxc] = c.checked; });
  $$('[data-mxr]', box).forEach((c) => c.onchange = () => { o.rows = ['red', 'green', 'phase', 'merge'].filter((k) => $(`[data-mxr="${k}"]`, box).checked); });
  $('#mx-n').onchange = (ev) => { o.n = +ev.target.value; };
  $('#mx-text').onchange = (ev) => { o.text = ev.target.value; };
  $('#mx-go').onclick = async () => {
    if (!o.rows.length) { toast('Tick at least one row.'); return; }
    const btn = $('#mx-go');
    btn.disabled = true; btn.textContent = 'Exporting…';
    try {
      const r = await api('export_montage', { key: d.key, ...o });
      toast(`Saved the montage (${{ png: 'PNG', tif: 'TIFF', svg: 'SVG' }[o.fmt]}).`, { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 });
    } catch (err) { fail(err); }
    btn.disabled = false; btn.textContent = 'Export';
  };
}

async function loadTree(key) {
  const wrap = $('#tree-wrap');
  if (!wrap) return;
  let d;
  try { d = await api('lineage?key=' + encodeURIComponent(key)); } catch (e) { wrap.innerHTML = `<p class="muted" style="padding:14px">${esc(e.message)}</p>`; return; }
  if (S.sc.sel !== key) return;
  wrap.innerHTML = treeSVG(d, key);
  $$('.node', wrap).forEach((g) => {
    const go = () => { S.sc.sel = g.dataset.key; S.sc.pinned = true; drawHeat(); loadTrack(g.dataset.key); };
    g.onclick = go;
    g.onkeydown = (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); go(); } };
  });
  const n = d.nodes.length, nd = d.nodes.filter((x) => x.children.length).length;
  $('#tree-sub').textContent = `Lineage of the selected cell: ${n} track${n === 1 ? '' : 's'}, ${nd} division${nd === 1 ? '' : 's'}, starting from cell ${d.nodes.length ? d.nodes[0].id : '–'}. Bars are coloured by phase over time; click a cell to inspect it.`;
  if (S.sc.scrollTree) { S.sc.scrollTree = false; $('#tree-card').scrollIntoView({ behavior: 'smooth', block: 'start' }); }
}

function treeSVG(d, selKey) {
  const byKey = Object.fromEntries(d.nodes.map((n) => [n.key, n]));
  const hours = d.hours, nF = hours.length;
  const dt = nF > 1 ? hours[1] - hours[0] : 1;
  const rows = {};
  let leaf = 0;
  const place = (k, depth) => {
    const n = byKey[k];
    if (!n || depth > 40) return 0;
    const kids = n.children.filter((c) => byKey[c]);
    if (!kids.length) { rows[k] = leaf++; return rows[k]; }
    const ys = kids.map((c) => place(c, depth + 1));
    rows[k] = (Math.min(...ys) + Math.max(...ys)) / 2;
    return rows[k];
  };
  place(d.root, 0);
  d.nodes.forEach((n) => { if (rows[n.key] == null) rows[n.key] = leaf++; });
  const W = Math.max(640, ($('#tree-wrap') || {}).clientWidth || 900), RH = 32, l = 24, r = 120, t = 16;
  const H = t + Math.max(1, leaf) * RH + 34;
  const xmax = hours[nF - 1] + dt;
  const X = (f) => l + (hours[Math.min(f, nF - 1)] + (f >= nF ? dt : 0)) / xmax * (W - l - r);
  const XE = (f) => l + (hours[f] + dt) / xmax * (W - l - r);
  const Y = (k) => t + rows[k] * RH + RH / 2;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Family tree" style="display:block">`;
  const st = niceStep(xmax);
  for (let x = 0; x <= xmax + 1e-6; x += st) {
    const px = l + x / xmax * (W - l - r);
    s += `<path d="M${px.toFixed(1)} ${t - 6}V${H - 28}" stroke="#1E2328"/><text x="${px.toFixed(1)}" y="${H - 12}" fill="#A0A8B2" font-size="10" font-family="ui-monospace,Menlo,monospace" text-anchor="middle">${x}${x + st > xmax ? ' h' : ''}</text>`;
  }
  // connectors
  d.nodes.forEach((n) => {
    const kids = n.children.filter((c) => byKey[c]);
    if (!kids.length) return;
    const xs = XE(n.end);
    const ys = kids.map(Y);
    s += `<path d="M${xs.toFixed(1)} ${Math.min(Y(n.key), ...ys).toFixed(1)}V${Math.max(Y(n.key), ...ys).toFixed(1)}" stroke="#7D8590" stroke-width="1.5" fill="none"/>`;
    kids.forEach((c) => { s += `<path d="M${xs.toFixed(1)} ${Y(c).toFixed(1)}H${X(byKey[c].start).toFixed(1)}" stroke="#7D8590" stroke-width="1.5" fill="none"/>`; });
  });
  d.nodes.forEach((n) => {
    const y = Y(n.key), sel = n.key === selKey;
    let bars = `<rect x="${X(n.start).toFixed(1)}" y="${(y - 7).toFixed(1)}" width="${Math.max(2, XE(n.end) - X(n.start)).toFixed(1)}" height="14" rx="3" fill="#23282D"/>`;
    let run = null;
    const flush = () => { if (run) bars += `<rect x="${X(run.f0).toFixed(1)}" y="${(y - 6).toFixed(1)}" width="${Math.max(1, XE(run.f1) - X(run.f0)).toFixed(1)}" height="12" fill="${PH_COL[run.s]}"/>`; };
    for (const [f, ph] of n.states) {
      if (run && ph === run.s && f === run.f1 + 1) run.f1 = f; else { flush(); run = { f0: f, f1: f, s: ph }; }
    }
    flush();
    const label = `Cell ${n.id}, ${num(hours[n.start])} to ${num(hours[n.end])} h, ${n.fate}`;
    s += `<g class="node" data-key="${esc(n.key)}" tabindex="0" role="button" aria-label="${esc(label)}"><title>${esc(label)}</title>
      <rect x="${(X(n.start) - 4).toFixed(1)}" y="${(y - 22).toFixed(1)}" width="${(XE(n.end) - X(n.start) + 8).toFixed(1)}" height="32" rx="5" fill="transparent" ${sel ? 'stroke="#FFFFFF" stroke-width="1.6"' : ''}/>
      ${bars}${n.low_conf ? `<rect x="${(X(n.start) - 3).toFixed(1)}" y="${(y - 7).toFixed(1)}" width="3" height="14" fill="#F7DFA0"/>` : ''}
      <text x="${(X(n.start) + 2).toFixed(1)}" y="${(y - 10).toFixed(1)}" fill="${sel ? '#FFFFFF' : '#C9D1DA'}" font-size="11" font-weight="${sel ? 700 : 500}" font-family="ui-monospace,Menlo,monospace">Cell ${n.id}</text>
      ${n.children.length ? '' : `<text x="${(XE(n.end) + 6).toFixed(1)}" y="${(y + 4).toFixed(1)}" fill="#A0A8B2" font-size="11">${esc(n.fate)}</text>`}</g>`;
  });
  return s + '</svg>';
}

async function loadDurations() {
  let d;
  try { d = await api('durations'); } catch (e) { return fail(e); }
  const conds = d.conditions;
  const groups = [['G1', 'G1'], ['S', 'S'], ['G2M', 'G2/M'], ['cycle', 'Full cycle']];
  $('#dur-chart').innerHTML = ixChart(() => durationsChart(conds));
  $('#dur-sub').textContent = `One dot per cell per phase, fully observed phases only; bars are medians. Every value is ± ${num(d.precision_h)} h (one frame). Censored phases are left out here and kept in the export.`;
  $('#dur-stats').innerHTML = groups.map(([k, name]) => `<div class="stat"><span class="small muted">Median ${name}</span>${conds.map((c) => {
    const med = k === 'cycle' ? c.median_cycle : c.median[k]; const n = (k === 'cycle' ? c.cycle : c.values[k]).length;
    return `<span class="mono small" style="color:${c.color}">${esc(c.name)}: ${med == null ? '–' : num(med) + ' h'} <span class="muted">(n = ${n})</span></span>`; }).join('')}</div>`).join('');
}

// Dot plot of phase durations by condition (Single cells page): hover a dot for its value, a
// column for median / quartiles / n; click a dot to open that cell.
function durationsChart(conds) {
  const groups = [['G1', 'G1'], ['S', 'S'], ['G2M', 'G2/M'], ['cycle', 'Full cycle']];
  let max = 12;
  conds.forEach((c) => { groups.forEach(([k]) => { (k === 'cycle' ? c.cycle : c.values[k]).forEach((v) => { max = Math.max(max, v); }); }); });
  const ymax = Math.ceil(max / 12) * 12;
  const W = 900, H = 280, l = 60, r = 10, t = 12, b = 44;
  const gw = (W - l - r) / groups.length;
  const sy = (v) => (H - b) - v / ymax * (H - b - t);
  const nc = Math.max(1, conds.length);
  const colW = Math.min(80, gw * 0.8 / nc);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Dot plot of phase durations by condition" style="width:100%;height:auto;display:block">`;
  for (let v = 0; v <= ymax; v += ymax / 4) s += `<path d="M${l} ${sy(v).toFixed(1)}H${W - r}" stroke="${v === 0 ? '#3A4148' : '#23282D'}"/><text x="${l - 8}" y="${(sy(v) + 4).toFixed(1)}" fill="#A0A8B2" font-size="11" font-family="ui-monospace,Menlo,monospace" text-anchor="end">${num(v)}</text>`;
  s += `<text x="16" y="${(t + H - b) / 2}" fill="#C9D1DA" font-size="12" text-anchor="middle" transform="rotate(-90 16 ${(t + H - b) / 2})">Duration (h)</text>`;
  const rnd = seeded(1);
  const panel = { type: 'box', x0: l, x1: W - r, y0: t, y1: H - b, boxes: [], dots: [], ring: '#FFFFFF' };
  groups.forEach(([k, name], gi) => {
    const cx = l + gw * (gi + 0.5);
    s += `<text x="${cx}" y="${H - b + 22}" fill="#E7E9EC" font-size="13" font-weight="600" text-anchor="middle">${name}</text>`;
    conds.forEach((c, ci) => {
      const x = cx + (ci - (nc - 1) / 2) * colW;
      const vals = k === 'cycle' ? c.cycle : c.values[k];
      const keys = k === 'cycle' ? [] : ((c.keys || {})[k] || []);
      vals.forEach((v, i) => {
        const xx = x + (rnd() - 0.5) * colW * 0.7, yy = sy(v);
        s += `<circle cx="${xx.toFixed(1)}" cy="${yy.toFixed(1)}" r="2.6" fill="${c.color}" fill-opacity="0.55"/>`;
        const key = keys[i] || null;
        panel.dots.push({ x: xx, y: yy, key, text: `${c.name} · ${name}: ${num(v)} h${key ? ` (cell ${key.split('-').pop()}, ${key.split('-')[0]})` : ''}` });
      });
      const med = k === 'cycle' ? c.median_cycle : c.median[k];
      if (med != null) s += `<path d="M${(x - colW * 0.42).toFixed(1)} ${sy(med).toFixed(1)}H${(x + colW * 0.42).toFixed(1)}" stroke="#FFFFFF" stroke-width="3" stroke-linecap="round"/>`;
      panel.boxes.push({ cx: x, half: colW / 2, name: c.name, title: `${c.name} · ${name}`, color: c.color, stats: boxStats([...vals].sort((a2, b2) => a2 - b2)), fmt: (v) => num(v) + ' h' });
    });
  });
  return { svg: s + '</svg>', panels: [panel] };
}

IX.onDot = (key) => openTrack(key, false);

// ---------------------------------------------------------------- keyboard + resize
document.addEventListener('keydown', (ev) => {
  if (S.view !== 'viewer' || !$('#modal').hidden || ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName)) return;
  if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') {
    ev.preventDefault();
    if (S.v.playing) togglePlay();
    goFrame(S.v.frame + (ev.key === 'ArrowRight' ? 1 : -1) * (ev.shiftKey ? 5 : 1));
  } else if (ev.key === ' ' && document.activeElement.tagName !== 'BUTTON') {
    ev.preventDefault();
    togglePlay();
  } else if (ev.key === 'x' || ev.key === 'X') {
    ev.preventDefault();
    toggleImage();
  } else if (ev.key === 'Delete' || ev.key === 'Backspace') {
    const c = (S.v.cells || []).find((x) => x.key === S.v.sel);
    if (c && !c.removed) { ev.preventDefault(); handRemove('object'); }
  } else if (ev.key === 'Home') goFrame(0);
  else if (ev.key === 'End') goFrame(S.st.experiment.hours.length - 1);
});
let rz;
window.addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { if (S.view === 'viewer') drawScatter(); if (S.view === 'cells') drawHeat(); }, 150); });

// ---------------------------------------------------------------- updates
function analysisRunning() { return !!(S.st && S.st.progress && S.st.progress.running); }

async function updateNow() {
  const ov = document.getElementById('overlay');
  ov.hidden = false;
  S.updating = true;
  stopPlay();
  try {
    const r = await api('update_now', {});
    $('#overlay-title').textContent = `Updating to version ${r.version}…`;
    const keep = new URLSearchParams({ view: S.view });
    if (S.v.well) { keep.set('w', S.v.well); keep.set('fd', S.v.field); keep.set('t', S.v.frame); }
    if (S.v.sel) keep.set('vs', S.v.sel);
    if (S.sc.sel) keep.set('cs', S.sc.sel);
    location.replace(r.url + '#' + keep.toString());
  } catch (e) {
    ov.hidden = true;
    S.updating = false;
    fail(e);
  }
}

// top bar: experiment name, "saved" indicator, update status, settings
function renderTopLeft() {
  const tl = document.getElementById('top-left');
  const e = S.st && S.st.experiment;
  tl.innerHTML = e ? `<span style="color:var(--text);font-weight:500">${esc(e.settings.experiment_name || e.summary.folder.split('/').pop())}</span>` : '';
  const sv = document.getElementById('saved');
  if (e && e.saved_at) {
    sv.hidden = false;
    sv.title = 'Settings, plate map, gates, track flags and results are saved automatically, as soon as you change them, in the “PIP-FUCCI results” folder next to the images.';
    sv.innerHTML = `${ICON.check}<span>Saved automatically${S.savedFlash ? '' : ` · ${esc(e.saved_at)}`}</span>`;
  } else sv.hidden = true;
}

function markSaved() {
  const sv = document.getElementById('saved');
  const now = new Date();
  if (S.st && S.st.experiment) S.st.experiment.saved_at = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  renderTopLeft();
  sv.style.color = '#5FD487';
  clearTimeout(S.savedT);
  S.savedT = setTimeout(() => { sv.style.color = ''; }, 1500);
}

let lastInput = Date.now();
['pointerdown', 'keydown', 'wheel'].forEach((t) => document.addEventListener(t, () => { lastInput = Date.now(); }, { passive: true }));

async function loadPrefs() {
  try { S.prefs = await api('prefs'); } catch (e) { S.prefs = S.prefs || { auto_check: true, auto_install: true, workers: 0, cpus: 1 }; }
  return S.prefs;
}

async function refreshUpdate() {
  let u;
  try { u = await api('update'); } catch (e) { clearTimeout(S.updTimer); S.updTimer = setTimeout(refreshUpdate, 20000); return; }
  S.upd = u;
  if (!S.prefs) await loadPrefs();
  const pill = document.getElementById('upd-pill');
  const banner = document.getElementById('banner');
  const ver = S.st ? S.st.version : '';
  if (u.just_updated) toast(`Mitosight is now version ${u.just_updated}.`);
  const busy = analysisRunning();
  if (!u.enabled) {  // running from source: just say a new release exists
    pill.innerHTML = u.available ? `<button class="pill ready" id="upd-btn">Download version ${esc(u.latest)}</button>` : `<span class="pill">Version <span class="mono">${esc(ver)}</span></span>`;
    const bt = $('#upd-btn'); if (bt) bt.onclick = () => api('open_url', { url: u.url }).catch(fail);
    banner.innerHTML = '';
  } else if (u.state === 'ready') {
    pill.innerHTML = `<button class="pill ready" id="upd-btn" ${busy ? 'disabled' : ''} title="${busy ? 'Available when the analysis has finished' : 'Switches to the new version in a few seconds; your experiment stays open'}">${ICON.down} Update now · ${esc(u.ready_version)}</button>`;
    $('#upd-btn').onclick = updateNow;
    if (S.bannerHidden !== u.ready_version && !S.prefs.auto_install) {
      banner.innerHTML = `<div class="banner"><div class="txt">${ICON.info}<span><strong>Version ${esc(u.ready_version)} of Mitosight is ready.</strong> <span class="muted">${busy ? 'You can update when the analysis finishes.' : 'Takes a few seconds; your experiment stays open.'}</span></span></div>
        <div style="display:flex;gap:8px"><button class="btn sm" id="upd-later">Later</button><button class="btn sm primary" id="upd-now" ${busy ? 'disabled' : ''} style="min-height:32px">Update now</button></div></div>`;
      $('#upd-now').onclick = updateNow;
      $('#upd-later').onclick = () => { S.bannerHidden = u.ready_version; banner.innerHTML = ''; };
    } else banner.innerHTML = '';
    // automatic install: when nothing is running and she hasn't touched the app for a minute
    if (S.prefs.auto_install && !busy && Date.now() - lastInput > 60000 && $('#modal').hidden && !S.updating) {
      toast(`Installing version ${u.ready_version}…`);
      updateNow();
    }
  } else if (u.state === 'downloading' || u.state === 'installing') {
    const pct = Math.round((u.progress || 0) * 100);
    pill.innerHTML = `<span class="pill" title="A new version is downloading in the background">Downloading ${esc(u.latest || 'update')} <span class="minibar"><div style="width:${pct}%"></div></span></span>`;
    banner.innerHTML = '';
  } else {
    const label = u.state === 'checking' ? 'Checking for updates…' : u.state === 'up_to_date' ? 'Up to date' : u.state === 'off' ? 'Automatic updates off' : u.state === 'error' ? 'Could not check for updates' : '';
    pill.innerHTML = `<button class="pill" id="upd-btn" style="cursor:pointer" title="${esc(u.message || 'Update settings')}">${u.state === 'up_to_date' ? ICON.check : u.state === 'error' ? ICON.warn : ''}<span class="mono">${esc(ver)}</span>${label ? ` · ${label}` : ''}</button>`;
    $('#upd-btn').onclick = openSettings;
    banner.innerHTML = '';
  }
  if (!$('#modal').hidden && S.modal === 'settings') settingsStatus();
  const fast = ['downloading', 'installing', 'checking'].includes(u.state) || u.state === 'ready';
  clearTimeout(S.updTimer);
  S.updTimer = setTimeout(refreshUpdate, fast ? 2000 : 20000);
}

function closeModal() { $('#modal').hidden = true; S.modal = null; }
$('#modal').addEventListener('click', (ev) => { if (ev.target.id === 'modal') closeModal(); });
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !$('#modal').hidden) closeModal(); });
document.getElementById('btn-settings').onclick = () => openSettings();

function settingsStatus() {
  const el = $('#set-status');
  if (!el || !S.upd) return;
  const u = S.upd;
  const when = u.checked_at ? new Date(u.checked_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : null;
  el.textContent = !u.enabled ? (u.available ? `Version ${u.latest} is available.` : 'Updates are handled by the installed app.')
    : u.state === 'ready' ? `Version ${u.ready_version} has downloaded and is ready.`
      : u.state === 'downloading' ? `Downloading version ${u.latest}…`
        : u.state === 'checking' ? 'Checking…'
          : u.state === 'error' ? `Could not check (${u.message || 'no connection'}).`
            : `You have the newest version${when ? ` (checked ${when})` : ''}.`;
}

async function openSettings() {
  const p = await loadPrefs();
  const box = $('#modal-box');
  const cores = Array.from({ length: p.cpus }, (_, i) => i + 1);
  box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><h2 id="modal-title" style="font-size:18px">Settings</h2><button class="icon-btn" id="m-close" aria-label="Close">${ICON.x}</button></div>
    <div><h3>Updates</h3>
      <label class="toggle"><input type="checkbox" id="p-check" ${p.auto_check ? 'checked' : ''}><span class="t"><strong>Check for updates automatically</strong><span>Looks for a new version when the app opens and every 15 minutes, and downloads it in the background.</span></span></label>
      <label class="toggle"><input type="checkbox" id="p-install" ${p.auto_install ? 'checked' : ''}><span class="t"><strong>Install updates automatically</strong><span>Switches to a downloaded version the next time the app is opened, or after a minute without use when no analysis is running. Your experiment stays open. When off, use the blue “Update now” button at the top right.</span></span></label>
      <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding-top:10px;border-top:1px solid #23282D"><button class="btn sm" id="p-now">Check now</button><span class="small muted" id="set-status"></span></div></div>
    <div><h3>Notifications</h3>
      <label class="toggle"><input type="checkbox" id="p-notify" ${p.notify !== false ? 'checked' : ''}><span class="t"><strong>Notify me when an analysis finishes</strong><span>A macOS notification and a bounce of the Dock icon. While it runs, the Dock icon shows the progress. The first time, macOS asks whether Mitosight may send notifications: click Allow.</span></span></label></div>
    <div><h3>Processing</h3>
      <div class="setrow"><div class="lbl"><label for="p-workers">Processor cores for analysis</label><span>Images are segmented in parallel, each core using about 0.3 GB of memory. Auto uses all but one core, keeping 3 GB free for macOS and other apps. This Mac has ${p.cpus} core${p.cpus === 1 ? '' : 's'}${p.mem_gb ? ` and ${p.mem_gb} GB of memory` : ''}${p.auto_workers ? `, so Auto uses ${p.auto_workers}` : ''}. If the Mac becomes sluggish during an analysis, choose fewer.</span></div>
        <select class="input" id="p-workers" style="flex:0 0 150px"><option value="0" ${!p.workers ? 'selected' : ''}>Auto${p.auto_workers ? ` (${p.auto_workers})` : ''}</option>${cores.map((n) => `<option value="${n}" ${p.workers === n ? 'selected' : ''}>${n}</option>`).join('')}</select></div></div>
    <div id="remote-set"></div>
    <div id="addons-set"></div>
    <div class="info">${ICON.check}<span>Everything is saved automatically: settings, plate map, gates, track flags and results go to the “PIP-FUCCI results” folder next to the images as soon as they change. There is no Save button to forget.</span></div>
    <div class="kv small"><span class="muted">Version</span><span class="mono">${esc(S.st.version)}</span></div>
    ${xmasOn() ? '<div><button type="button" class="xm-egg-btn" id="xm-open" aria-expanded="false"><span class="xm-mini" aria-hidden="true"></span>Something is hatching…</button><div id="xmas-box"></div></div>' : ''}`;
  $('#modal').hidden = false;
  S.modal = 'settings';
  if ($('#xm-open')) $('#xm-open').onclick = toggleXmas;
  settingsStatus();
  $('#m-close').onclick = closeModal;
  $('#m-close').focus();
  const save = async (patch) => { try { S.prefs = await api('prefs', patch); refreshUpdate(); } catch (e) { fail(e); } };
  $('#p-check').onchange = (ev) => save({ auto_check: ev.target.checked });
  $('#p-install').onchange = (ev) => save({ auto_install: ev.target.checked });
  $('#p-workers').onchange = (ev) => save({ workers: parseInt(ev.target.value, 10) });
  $('#p-notify').onchange = (ev) => save({ notify: ev.target.checked });
  renderRemoteSettings();
  renderAddonSettings();
  $('#p-now').onclick = async () => {
    $('#set-status').textContent = 'Checking…';
    try { await api('check_updates', {}); setTimeout(refreshUpdate, 1500); setTimeout(refreshUpdate, 5000); } catch (e) { fail(e); }
  };
}

// ---- Christmas egg (bottom of Settings) ------------------------------------------------------------
// A small surprise for Isabella: an egg in the snow with a countdown sign; three taps (or Christmas Day)
// hatch it and a penguin says Merry Christmas. Shown until 25 Dec 2026, then it disappears by itself.
const XMAS_END = new Date(2026, 11, 26); // local midnight after Christmas Day
const xmasOn = () => new Date() < XMAS_END;
const XM = { taps: 0, hatched: false, timer: null, flakes: null };
const XM_HEART = 'M12 21 C5 15 1 11.5 1 7 C1 3.5 3.8 1 7 1 C9.2 1 11 2.2 12 4 C13 2.2 14.8 1 17 1 C20.2 1 23 3.5 23 7 C23 11.5 19 15 12 21 Z';
const XM_CRACKS = ['M14 152 L52 134 L78 160 L112 128', 'M112 128 L140 158 L168 130', 'M168 130 L192 156 L218 140'];

function xmasLeft() {
  const now = new Date();
  const isXmas = now.getMonth() === 11 && now.getDate() === 25;
  const ms = isXmas ? 0 : Math.max(0, new Date(now.getFullYear(), 11, 25) - now);
  const pad = (n) => String(n).padStart(2, '0');
  return { isXmas, units: [[String(Math.floor(ms / 864e5)), 'days'], [pad(Math.floor(ms / 36e5) % 24), 'hrs'],
    [pad(Math.floor(ms / 6e4) % 60), 'min'], [pad(Math.floor(ms / 1e3) % 60), 'sec']] };
}

function toggleXmas() {
  const box = $('#xmas-box');
  const open = !box.innerHTML;
  $('#xm-open').setAttribute('aria-expanded', String(open));
  clearInterval(XM.timer);
  if (!open) { box.innerHTML = ''; return; }
  renderXmas();
  XM.timer = setInterval(() => {
    const b = $('#xmas-box');
    if (!b || !b.innerHTML) { clearInterval(XM.timer); return; }
    const { isXmas, units } = xmasLeft();
    if (isXmas !== XM.wasXmas) { renderXmas(); return; } // midnight on Christmas Eve: hatch
    units.forEach(([v], i) => { const el = $(`#xm-u${i}`); if (el) el.textContent = v; });
  }, 1000);
}

function renderXmas() {
  const box = $('#xmas-box');
  if (!box) return;
  const { isXmas, units } = xmasLeft();
  XM.wasXmas = isXmas;
  const hatched = XM.hatched || isXmas;
  const P = (l, t, w, h, css, cls = '') => `<div class="a ${cls}" aria-hidden="true" style="left:${l}px;top:${t}px;width:${w}px;height:${h}px;${css}"></div>`;
  const round = 'border-radius:50%;';
  if (!XM.flakes) {
    let seed = 7;
    const rnd = () => { seed = (seed * 9301 + 49297) % 233280; return seed / 233280; };
    XM.flakes = Array.from({ length: 16 }, () => {
      const sz = 3 + Math.round(rnd() * 4);
      return `<div class="xm-flake" aria-hidden="true" style="left:${Math.round(rnd() * 500)}px;width:${sz}px;height:${sz}px;opacity:${(0.45 + rnd() * 0.5).toFixed(2)};animation-duration:${(7 + rnd() * 6).toFixed(1)}s;animation-delay:-${(rnd() * 12).toFixed(1)}s"></div>`;
    }).join('');
  }
  const sign = isXmas
    ? '<div style="position:relative;margin:8px 0;font-size:24px;font-weight:600;line-height:1.1;color:#FFF1DD">Merry Christmas!</div>'
    : `<div style="position:relative;font-size:15px;font-weight:600;color:#FFF1DD">Christmas in</div>
       <div style="position:relative;display:flex;gap:6px;justify-content:center;margin-top:8px">${units.map(([v, lab], i) => `<div style="width:40px;padding:5px 0;border-radius:7px;background:#7B4523"><div id="xm-u${i}" style="font-size:20px;font-weight:600;line-height:1;color:#FFF7EA">${v}</div><div style="margin-top:2px;font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#F6DCC0">${lab}</div></div>`).join('')}</div>`;
  const heart = (l, t, w, fill, delay) => `<svg class="a xm-float" aria-hidden="true" width="${w}" height="${Math.round(w * 0.9)}" viewBox="0 0 24 22" style="left:${l}px;top:${t}px;animation-delay:${delay}s"><path d="${XM_HEART}" fill="${fill}"></path></svg>`;
  const egg = `<button type="button" id="xm-egg" class="a" aria-label="Tap the egg to help it hatch" style="left:280px;top:150px;width:120px;height:156px;padding:0;border:0;background:none;cursor:pointer">
      <div class="${XM.taps ? 'xm-shake' : 'xm-wobble'}" style="position:relative;width:120px;height:156px;border-radius:50% 50% 50% 50% / 60% 60% 40% 40%;background:#FBF5E9;box-shadow:inset -12px -8px 0 #EFE5D2">
        ${P(31, 36, 6, 5, round + 'background:#E4D6BE')}${P(73, 27, 5, 4, round + 'background:#E4D6BE')}${P(83, 104, 7, 6, round + 'background:#E4D6BE')}${P(25, 112, 5, 4, round + 'background:#E4D6BE')}${P(52, 130, 4, 4, round + 'background:#E4D6BE')}
        <svg class="a" aria-hidden="true" style="left:0;top:0" width="120" height="156" viewBox="0 0 230 300" fill="none" stroke="#8A7A62" stroke-width="6" stroke-linecap="round" stroke-linejoin="round">${XM_CRACKS.slice(0, XM.taps).map((d) => `<path d="${d}"></path>`).join('')}</svg>
      </div></button>
    <div class="a" style="left:0;right:0;bottom:14px;text-align:center;font-size:12px;font-weight:700;color:#4E5E78">Hatches on Christmas morning</div>`;
  const navy = 'background:#0E1420;box-shadow:0 0 0 2px #4A6189;'; // moonlit rim, so the penguin stands out from the night sky
  const penguin = `<div class="a xm-rise" style="left:285px;top:120px;width:110px;height:154px">
      ${P(1, 77, 22, 50, round + navy + 'transform:rotate(20deg)')}${P(87, 53, 22, 50, round + navy + 'transform:rotate(-40deg)', 'xm-wave')}
      ${P(11, 22, 88, 132, 'border-radius:48% 48% 45% 45% / 55% 55% 45% 45%;' + navy)}${P(27, 62, 55, 88, round + 'background:#FFFFFF')}${P(23, 34, 64, 51, round + 'background:#FFFFFF')}
      ${P(38, 50, 8, 9, round + 'background:#0E1420')}${P(64, 50, 8, 9, round + 'background:#0E1420')}${P(41, 52, 3, 3, round + 'background:#FFFFFF')}${P(67, 52, 3, 3, round + 'background:#FFFFFF')}
      ${P(30, 64, 11, 6, round + 'background:#F6A6B2')}${P(69, 64, 11, 6, round + 'background:#F6A6B2')}${P(49, 60, 12, 8, 'border-radius:50% 50% 50% 50% / 30% 30% 70% 70%;background:#F5A623')}
      ${P(27, -4, 55, 41, 'background:#D7263D;clip-path:polygon(58% 0,100% 100%,0 100%);transform:rotate(-10deg)')}${P(50, -11, 13, 13, round + 'background:#FFFFFF')}${P(21, 27, 68, 12, 'border-radius:7px;background:#FFFFFF;transform:rotate(-6deg)')}
    </div>
    <svg class="a" aria-hidden="true" width="120" height="78" viewBox="0 0 230 150" style="left:280px;top:231px"><path d="M0 12 L26 2 L52 24 L82 4 L112 26 L142 6 L172 24 L202 4 L230 16 L230 40 Q230 150 115 150 Q0 150 0 40 Z" fill="#FBF5E9"></path><path d="M190 30 L230 16 L230 40 Q230 140 130 150 Q200 120 190 30 Z" fill="#EFE5D2"></path></svg>
    <svg class="a" aria-hidden="true" width="88" height="57" viewBox="0 0 170 110" style="left:410px;top:262px;transform:rotate(24deg)"><path d="M0 96 Q4 0 85 0 Q166 0 170 96 L148 84 L122 104 L96 86 L70 106 L44 86 L20 104 Z" fill="#FBF5E9"></path></svg>
    <div class="a xm-pop" style="left:210px;top:16px;width:220px;box-sizing:border-box;padding:12px 14px;border-radius:18px;background:#FFFFFF;text-align:center">
      <div class="a" aria-hidden="true" style="left:121px;bottom:-7px;width:14px;height:14px;background:#FFFFFF;transform:rotate(45deg)"></div>
      <div style="position:relative;font-size:20px;font-weight:600;line-height:1.2">Merry Christmas</div>
      <div style="position:relative;display:flex;gap:6px;align-items:center;justify-content:center;font-size:20px;font-weight:600;line-height:1.2">my Isami <svg role="img" aria-label="love" width="20" height="18" viewBox="0 0 24 22"><path d="${XM_HEART}" fill="#E0475B"></path></svg></div>
    </div>
    ${heart(190, 70, 13, '#F6A6B2', 1.2)}${heart(448, 96, 11, '#E0475B', 2.2)}${heart(420, 150, 10, '#F6A6B2', 3)}
    ${isXmas ? '' : '<button type="button" id="xm-reset" class="a" style="right:12px;bottom:12px;height:32px;padding:0 12px;border:0;border-radius:16px;background:#1B2A4A;color:#FFFFFF;font:inherit;font-size:12px;font-weight:700;cursor:pointer">Put the egg back</button>'}`;
  box.innerHTML = `<div class="xm-scene" role="group" aria-label="A Christmas surprise">
    ${P(440, 22, 44, 44, round + 'background:#F3EAD3')}${P(60, 92, 3, 3, round + 'background:#F3EAD3')}${P(300, 78, 3, 3, round + 'background:#F3EAD3')}${P(380, 120, 3, 3, round + 'background:#F3EAD3')}
    ${XM.flakes}
    ${hatched ? '' : '<div class="a" style="left:20px;top:16px"><div style="font-size:20px;font-weight:600;color:#FFFFFF">Something is hatching</div><div style="margin-top:3px;font-size:12px;font-weight:600;color:#C5D3EA">Can’t wait? Tap the egg three times</div></div>'}
    ${P(200, 250, 440, 240, round + 'background:#D3DFEE')}${P(-80, 280, 680, 340, round + 'background:#EDF3FA')}
    ${P(104, 200, 14, 122, 'border-radius:4px;background:#6E4524')}${P(86, 310, 50, 18, round + 'background:#EDF3FA')}
    <div class="a" style="left:26px;top:118px;width:210px;box-sizing:border-box;padding:18px 12px 12px;border-radius:10px;background:#A8693A;border:3px solid #7E4B26;transform:rotate(-3deg);text-align:center">
      <div class="a" aria-hidden="true" style="left:0;right:0;top:33%;height:2px;background:#8E5630"></div><div class="a" aria-hidden="true" style="left:0;right:0;top:66%;height:2px;background:#8E5630"></div>
      <div class="a" aria-hidden="true" style="left:-7px;right:-7px;top:-11px;height:18px;border-radius:10px;background:#F7FAFD"></div>
      ${sign}
    </div>
    ${P(274, 287, 132, 22, round + 'background:#C7D5E8')}
    ${hatched ? penguin : egg}
    ${P(268, 293, 144, 30, round + 'background:#EDF3FA;pointer-events:none')}
  </div>`;
  if ($('#xm-egg')) $('#xm-egg').onclick = () => {
    XM.taps = Math.min(3, XM.taps + 1);
    renderXmas();
    if (XM.taps === 3) setTimeout(() => { XM.hatched = true; renderXmas(); }, 600);
  };
  if ($('#xm-reset')) $('#xm-reset').onclick = () => { XM.taps = 0; XM.hatched = false; renderXmas(); };
}

function renderAddonSettings() {
  const box = $('#addons-set');
  if (!box) return;
  const ad = S.st.addons || {};
  const p = S.st.progress || {};
  const items = Object.entries(ad.addons || {}).map(([id, a]) => {
    const busy = p.running && p.job === 'addon' && p.experiment === a.title;
    const st = a.installed ? `<span style="color:#7FD69B">installed</span>${a.info && a.info.installed ? ` ${esc(a.info.installed)}` : ''}` : busy ? `installing: ${esc(p.stage || '')} ${Math.round((p.fraction || 0) * 100)}%` : `not installed · ${esc(a.download)}`;
    const btn = a.installed ? `<button class="btn sm" data-addon-rm="${id}">Remove</button>` : `<button class="btn sm" data-addon-in="${id}" ${!ad.supported || p.running ? 'disabled' : ''}>Install</button>`;
    return `<div class="setrow"><div class="lbl"><span><strong style="color:var(--text)">${esc(a.title)}</strong></span><span>${esc(a.what)} · ${st}</span></div>${btn}</div>`;
  }).join('');
  box.innerHTML = `<h3>AI add-ons</h3><p class="small muted" style="margin:0 0 10px">Optional, downloaded once and kept in this Mac’s Application Support folder; Remove frees the space.${ad.supported ? '' : ' ' + esc(ad.why || '')}</p>${items}`;
  $$('[data-addon-in]').forEach((b) => b.onclick = () => installAddon(b.dataset.addonIn).then(renderAddonSettings));
  $$('[data-addon-rm]').forEach((b) => b.onclick = async () => {
    try { S.st.addons = await api('addon_remove', { addon: b.dataset.addonRm }); renderAddonSettings(); } catch (err) { fail(err); }
  });
}

function prettyCloud(path) {
  // ~/Library/CloudStorage/OneDrive-McGillUniversity/Lab/PIP → OneDrive (McGillUniversity) › Lab › PIP
  const m = path.match(/\/Library\/CloudStorage\/([^/]+)\/?(.*)$/);
  if (!m) return path;
  const [svc, acct] = m[1].split(/-(.+)/);
  return [`${svc}${acct ? ` (${acct})` : ''}`, ...m[2].split('/').filter(Boolean)].join(' › ');
}

async function renderRemoteSettings(r) {
  const box = $('#remote-set');
  if (!box) return;
  if (!r) { try { r = await api('remote'); } catch (e) { box.innerHTML = ''; return; } }
  const others = r.workers.filter((w) => !w.me);
  const target = others.find((w) => w.online) || others[0];
  const vt = (v) => String(v || '0').split('.').map((x) => parseInt(x, 10) || 0);
  const older = (v) => { const a = vt(v), b = vt(r.version); for (let i = 0; i < 3; i++) { if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) < (b[i] || 0); } return false; };
  const wl = r.workers.map((w) => `<li><strong>${esc(w.name)}</strong>${w.me ? ' (this Mac)' : ''}${w.computer && w.computer !== w.name ? ` <span class="muted">“${esc(w.computer)}”</span>` : ''} · <span style="color:${w.online ? '#7FD69B' : '#F7DFA0'}">${w.online ? 'on' : 'not seen'}</span>, last seen ${esc(w.seen)}${w.busy ? ' · analysing' : w.doing ? ` · busy: ${esc(w.doing)}` : ''} · version ${esc(w.version || '?')}${!w.me && older(w.version) ? ' <span style="color:#F7DFA0">(older: open Mitosight on it and click Update)</span>' : ''}</li>`).join('');
  box.innerHTML = `<h3>Analyse on another Mac</h3>
    <p class="small muted" style="margin:0 0 10px">Both Macs sync the same OneDrive folder, with the experiments inside it. One Mac (say the Mac mini) does the analyses; the other sends them and both show the results. This Mac: <strong style="color:var(--text)">${esc(r.me)}</strong>${r.me_computer && r.me_computer !== r.me ? ` (“${esc(r.me_computer)}”)` : ''}.</p>
    <div class="setrow"><div class="lbl"><span><strong style="color:var(--text)">Shared folder</strong></span><span style="word-break:break-all" title="${esc(r.shared || '')}">${r.shared ? esc(prettyCloud(r.shared)) : 'Not set'}${r.shared && !r.shared_ok ? ' (not found on this Mac)' : ''}</span></div>
      <button class="btn sm" id="r-pick">${r.shared ? 'Change…' : 'Choose…'}</button></div>
    <label class="toggle"><input type="checkbox" id="r-worker" ${r.worker ? 'checked' : ''} ${r.shared_ok ? '' : 'disabled'}><span class="t"><strong>Run analyses sent from my other Macs</strong><span>Turn this on for the Mac mini. While on, this Mac stays awake (the screen can still turn off or lock) and analyses what the other Macs send, one at a time. Leave Mitosight open: minimise it rather than closing it.</span></span></label>
    ${r.worker ? `<div class="info" style="margin:6px 0 10px">${ICON.check}<span>On this Mac: in System Settings › Energy, turn on “Prevent automatic sleeping when the display is off”. In Finder, right-click the shared folder › “Always Keep on This Device”, so the images are on this Mac when it needs them.
      <span style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap"><button class="btn sm" id="r-login">Open Mitosight when this Mac starts</button><span class="small muted" id="r-login-msg"></span></span></span></div>` : ''}
    <div class="setrow"><div class="lbl"><label for="r-runon">Run analyses on</label><span>Experiments inside the shared folder are analysed on the chosen Mac; others stay on this Mac.</span></div>
      <select class="input" id="r-runon" style="flex:0 0 220px" ${r.shared_ok ? '' : 'disabled'}><option value="here" ${r.run_on !== 'remote' ? 'selected' : ''}>This Mac</option><option value="remote" ${r.run_on === 'remote' ? 'selected' : ''}>${target ? esc(target.name) : 'The other Mac'}</option></select></div>
    ${wl ? `<ul class="small" style="margin:8px 0 0;padding-left:18px;color:var(--text2)">${wl}</ul>` : r.shared_ok ? '<p class="small muted" style="margin:8px 0 0">No Mac has “Run analyses sent from my other Macs” on yet.</p>' : ''}
    ${r.root ? `<p class="small muted" style="margin:8px 0 0">The Macs meet in “Mitosight jobs” at the top of this OneDrive: <span class="mono">${esc(prettyCloud(r.root))}</span>.</p>` : ''}
    ${listenHTML(r)}
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;align-items:center"><span class="small muted">Not working?</span>
      <button class="btn sm" data-diag="copy">Copy diagnostics</button><button class="btn sm" data-diag="email">Email diagnostics to Abed</button><button class="btn sm ghost" data-diag="save">Save to the Desktop</button></div>`;
  $$('[data-diag]', box).forEach((b) => b.onclick = () => diagAction(b.dataset.diag));
  const save = async (patch) => { try { const n = await api('remote_prefs', patch); renderRemoteSettings(n); await refreshState(); if (S.view === 'experiment') render(); } catch (e) { fail(e); } };
  $('#r-pick').onclick = async () => { try { const n = await api('pick_shared', {}); renderRemoteSettings(n); await refreshState(); } catch (e) { fail(e); } };
  $('#r-worker').onchange = (ev) => save({ worker: ev.target.checked });
  $('#r-runon').onchange = (ev) => save({ run_on: ev.target.value });
  const lg = $('#r-login');
  if (lg) lg.onclick = async () => { try { await api('login_item', {}); $('#r-login-msg').textContent = 'Done: Mitosight opens when this Mac starts.'; } catch (e) { $('#r-login-msg').textContent = e.message || String(e); } };
}

// On the Mac that analyses: is it listening, and if not, why (what Settings say, or the folder error).
function listenHTML(r) {
  if (!r.worker) return '';
  const l = r.loop || {};
  if (l.state === 'listening') return `<div class="info" style="margin-top:8px">${ICON.check}<span>Listening: this Mac checked in to the shared folder ${esc(l.beat_ago || 'just now')}${r.working_on ? ', and is analysing something sent from another Mac' : ''}.</span></div>`;
  const why = l.reason || 'starting…';
  return `<div class="err" style="margin-top:8px"><strong>Not listening.</strong> ${esc(why)}${l.last_error ? `<br><span class="small mono">${esc(l.last_error)}</span>` : ''}</div>`;
}

// ---------------------------------------------------------------- start
(async function start() {
  try {
    const h = new URLSearchParams(location.hash.slice(1));  // coming back after "Update now"
    if (VIEWS.includes(h.get('view'))) S.view = h.get('view');
    if (h.get('w')) { S.v.well = h.get('w'); S.v.field = parseInt(h.get('fd'), 10) || 1; S.v.frame = parseInt(h.get('t'), 10) || 0; }
    if (h.get('vs')) S.v.sel = h.get('vs');
    if (h.get('cs')) { S.sc.sel = h.get('cs'); S.sc.pinned = true; }
    history.replaceState(null, '', location.pathname);
    await refreshState();
    if (S.view !== 'experiment' && !hasResults()) S.view = 'experiment';
    updateSteps();
    render();
    refreshUpdate();
  } catch (e) { fail(e); }
})();


// ---------------------------------------------------------------- Drug ideas (step 6)
S.drugs = { lines: null, model: null, goal: 'stop', only: true, res: null, info: null };

const GOAL_LINES = {
  stop: 'Fewer cells after 5 days: any drug that stops or slows the cycle (or kills cells).',
  G1: 'Drugs known to stop cells before S phase, such as CDK4/6 inhibitors.',
  S: 'Drugs known to stall DNA replication, such as ribonucleotide-reductase or thymidylate-synthase inhibitors.',
  'G2/M': 'Drugs known to stop cells in G2 or mitosis, such as tubulin, Aurora kinase and PLK1 inhibitors.',
};

async function renderDrugs() {
  const D = S.drugs;
  if (!D.info) {
    main.innerHTML = header(6, 'Drug ideas') + '<p class="muted">Loading…</p>';
    try { D.info = await api('drugs'); } catch (err) { return fail(err); }
  }
  const p = S.st.progress || {};
  const busy = p.running && (p.job === 'drugdata' || p.job === 'predict');
  const intro = `<p class="muted" style="max-width:900px;margin:-6px 0 16px">Which drugs could push your cells where you want them in the cycle. Pick your cell line and a goal; then choose where the answer comes from. These are ideas to test with PIP-FUCCI, not results.</p>`;
  if (!D.info.have_measured) {
    main.innerHTML = header(6, 'Drug ideas') + intro + `<section class="card"><div class="card-head"><div><h2>Get the drug data first</h2>
      <p>The measured drug screen (PRISM: 4,518 drugs on 578 cancer cell lines) and the list of cell lines (DepMap) are downloaded once, about 43 MB, and kept on this Mac.</p></div></div>
      ${busy ? progressHTML(p) : `<div><button class="btn primary" id="dr-get">Download the drug data (43 MB)</button></div>`}</section>`;
    const g = $('#dr-get'); if (g) g.onclick = async () => { try { await api('drug_data', {}); startPolling(); renderDrugs(); } catch (err) { fail(err); } };
    const c = $('#btn-cancel'); if (c) c.onclick = () => api('cancel', {});
    return;
  }
  if (!D.lines) {
    try { D.lines = (await api('drug_lines')).lines; } catch (err) { return fail(err); }
  }
  const line = D.lines.find((l) => l.id === D.model);
  const ad = (S.st.addons || {}).addons || {};
  const cg = ad.cellgemma, stt = ad.state;
  const goals = Object.entries(D.info.goals).map(([k, t]) => `<button type="button" class="choice" role="radio" data-goal="${esc(k)}" aria-pressed="${D.goal === k}"><span class="cname">${esc(t)}</span><span class="cline">${esc(GOAL_LINES[k])}</span></button>`).join('');
  const sources = `<div class="choices3">
    <div class="choice static" aria-pressed="true"><span class="cname">Measured: PRISM screen</span><span class="cline">Real cells: how many of your line were left 5 days after each drug at 2.5 µM, against untreated. ${line && !line.prism ? '<strong>Not measured for this line.</strong>' : ''}</span></div>
    <div class="choice static" aria-pressed="${!!(D.res && D.res.rows.some((r) => r.pred))}"><span class="cname">Predicted: CellGemma <span class="aitag">AI</span></span><span class="cline">Google DeepMind’s model predicts how your line’s genes respond to each drug; the app reads the cell-cycle genes from it. Slow: about 5–10 min per drug on the Mac mini, so 10 drugs take an hour or two.</span>
      ${!cg ? '<span class="small muted">Coming in the next update.</span>' : !cg.can && !cg.installed ? `<span class="small muted">${esc(cg.why)}</span>` : cg.installed ? `<button class="btn sm" id="dr-pred" ${!line || busy || p.running ? 'disabled' : ''}>${line && !line.prism ? `Predict for 10 drugs known to act in ${D.goal === 'stop' ? 'any phase' : esc(D.goal)}` : 'Predict for the top 10'}</button>` : `<button class="btn sm" data-addon-in="cellgemma" ${p.running ? 'disabled' : ''}>Install CellGemma (${esc(cg.download)})</button>`}</div>
    <div class="choice static" aria-pressed="false"><span class="cname">Predicted: Arc State <span class="aitag">AI</span></span><span class="cline">Arc Institute’s virtual cell model simulates each drug on your own cells. It needs single-cell RNA-seq of your untreated cells (an .h5ad file), which most labs do not have. About 380 drugs (the Tahoe screen); 10–20 min per run. Exploratory: in our check on real cells it did not reliably call known drugs.</span>
      ${!stt ? '<span class="small muted">Coming in a later update.</span>' : !stt.can && !stt.installed ? `<span class="small muted">${esc(stt.why)}</span>` : stt.installed ? `<button class="btn sm" id="dr-state" ${busy || p.running ? 'disabled' : ''}>Choose single-cell file and predict…</button>` : `<button class="btn sm" data-addon-in="state" ${p.running ? 'disabled' : ''}>Install Arc State (${esc(stt.download)})</button>`}</div></div>`;
  const res = D.res;
  const anyPred = res && res.rows.some((r) => r.pred);
  const anyState = res && res.rows.some((r) => r.pred_state);
  const predCell = (q) => q ? esc(q.call) + `<div class="muted" title="Mean predicted change (log) of the G1/S and G2/M gene programs; top genes up: ${esc((q.up || []).slice(0, 8).join(', '))}; down: ${esc((q.down || []).slice(0, 8).join(', '))}">G1/S ${q.g1s > 0 ? '+' : ''}${num(q.g1s, 2)} · G2/M ${q.g2m > 0 ? '+' : ''}${num(q.g2m, 2)}</div>` : '<span class="muted">–</span>';
  const table = !res ? '' : `<section class="card"><div class="card-head"><div><h2>${esc(res.goal_text)} · ${esc(res.line)}</h2>
      <p>${res.predicted_only ? `${res.rows.length} drugs known to act in ${res.goal === 'stop' ? 'the cycle' : esc(res.goal)}, ranked by how well CellGemma’s prediction fits your goal. PRISM did not measure this line.` : `${res.n.toLocaleString()} drugs${res.goal !== 'stop' && D.only ? ` known to act in ${esc(res.goal)}` : ''}, strongest first${res.n > res.rows.length ? ` (top ${res.rows.length} shown)` : ''}. “Cells left” is after 5 days at 2.5 µM, against untreated; “vs other lines” below 0 means your line responds more than most.`}</p></div>
      <button class="btn" id="dr-export">${ICON.down} Save as CSV</button></div>
    ${res.rows.length ? `<div class="tablewrap"><table class="tbl"><thead><tr><th>Drug</th><th>Mechanism</th><th>Known to stop cells in</th><th style="text-align:right">Cells left</th><th style="text-align:right">vs other lines</th>${anyPred ? '<th>Predicted (CellGemma)</th>' : ''}${anyState ? '<th>Predicted (Arc State)</th>' : ''}</tr></thead><tbody>
      ${res.rows.map((r) => `<tr><td><strong>${esc(r.name)}</strong>${r.clinical ? `<div class="small muted">${esc(r.clinical)}</div>` : ''}</td><td class="small">${esc(r.moa || '–')}${r.target ? `<div class="muted">${esc(r.target.split(',').slice(0, 4).join(', '))}</div>` : ''}</td><td>${r.phase ? `<span class="ph-tag">${esc(r.phase)}</span> <span class="small muted">${esc(r.why)}</span>` : r.why ? `<span class="small muted">${esc(r.why)}</span>` : '<span class="muted">–</span>'}</td><td class="mono" style="text-align:right">${r.left_pct == null ? '–' : num(r.left_pct, 0) + '%'}</td><td class="mono" style="text-align:right">${r.z == null ? '–' : num(r.z, 1)}</td>${anyPred ? `<td class="small">${predCell(r.pred)}</td>` : ''}${anyState ? `<td class="small">${predCell(r.pred_state)}</td>` : ''}</tr>`).join('')}</tbody></table></div>` : '<p class="muted">No drug in the screen is known to act in that phase. Choose “Stop or slow the cell cycle” to see every drug.</p>'}
    <p class="small muted" style="margin:10px 0 0">Measured: ${esc(D.info.cite)} Viability at one dose, not the cell cycle itself: check the best ideas with PIP-FUCCI before relying on them.${res.pred_note ? ` Predicted: ${esc(res.pred_note)} CellGemma was trained on single-cell data; this line’s baseline is bulk RNA-seq, so read the predictions as rough.` : ''}${res.state_note ? ` ${esc(res.state_note)} Exploratory: on untreated cells of two lines from its own training screen, State did not reliably give the expected direction for CDK4/6 inhibitors or antimitotics.` : ''}</p></section>`;
  const opts = D.lines.map((l) => `<option value="${esc(l.name)} · ${esc(l.lineage || l.disease || '')}${l.prism ? '' : ' (no PRISM data)'}"></option>`).join('');
  main.innerHTML = header(6, 'Drug ideas') + intro + `<section class="card"><div class="methods">
      <div class="mrow"><div class="mlabel">Cell line</div><div><input class="input" id="dr-line" list="dr-lines" placeholder="Type to search, e.g. HeLa, A549, MCF7" value="${line ? esc(`${line.name} · ${line.lineage || line.disease || ''}${line.prism ? '' : ' (no PRISM data)'}`) : ''}" style="width:min(520px,100%)"><datalist id="dr-lines">${opts}</datalist>
        <div class="small muted" style="margin-top:6px">${line ? `${esc(line.disease || line.lineage)} · DepMap ${esc(line.id)} · ${line.prism ? 'measured in the PRISM screen' : 'not in the PRISM screen (predictions only)'}` : `${D.lines.length.toLocaleString()} cell lines from DepMap. Not there? Pick the closest line of the same tissue.`}</div></div></div>
      <div class="mrow"><div class="mlabel">Goal</div><div class="choices goals" role="radiogroup" aria-label="Goal">${goals}</div></div>
      ${D.goal !== 'stop' ? `<div class="mrow"><div class="mlabel"></div><label class="small"><input type="checkbox" id="dr-only" ${D.only ? 'checked' : ''}> Only drugs known to act in ${esc(D.goal)} (untick to rank every drug)</label></div>` : ''}
      <div class="mrow"><div class="mlabel">Where the answer comes from</div>${sources}</div>
    </div>${busy ? progressHTML(p) : ''}</section>` + table;
  const rerank = async () => {
    if (!D.model) return;
    const l = D.lines.find((x) => x.id === D.model);
    if (l && !l.prism) { if (!(D.res && D.res.predicted_only && D.res.model === D.model)) D.res = null; renderDrugs(); return; }
    try { D.res = await api('drug_rank', { model: D.model, goal: D.goal, only_phase: D.only }); renderDrugs(); } catch (err) { fail(err); }
  };
  $('#dr-line').onchange = (ev) => {
    const v = ev.target.value;
    const l = D.lines.find((x) => v.startsWith(x.name + ' · ') || v === x.name);
    if (!l) { toast('Pick a cell line from the list.', { bad: true }); return; }
    D.model = l.id; D.res = null; rerank(); if (!l.prism) renderDrugs();
  };
  $$('[data-goal]').forEach((b) => b.onclick = () => { D.goal = b.dataset.goal; rerank(); if (!D.model) renderDrugs(); });
  const only = $('#dr-only'); if (only) only.onchange = (ev) => { D.only = ev.target.checked; rerank(); };
  const ex = $('#dr-export'); if (ex) ex.onclick = async () => { try { const r = await api('drug_export', {}); toast('Saved: ' + r.path); } catch (err) { fail(err); } };
  $$('[data-addon-in]').forEach((b) => b.onclick = () => installAddon(b.dataset.addonIn));
  const pr = $('#dr-pred'); if (pr) pr.onclick = async () => { try { await api('drug_predict', { model: D.model, goal: D.goal, n: 10 }); startPolling(); renderDrugs(); } catch (err) { fail(err); } };
  const stb = $('#dr-state'); if (stb) stb.onclick = async () => {
    try { const r = await api('drug_predict_state', { model: D.model, goal: D.goal, n: 20 }); if (r.ok) { startPolling(); renderDrugs(); } } catch (err) { fail(err); }
  };
  const c = $('#btn-cancel'); if (c) c.onclick = () => api('cancel', {});
  if (D.model && !D.res && line && line.prism) rerank();
}
