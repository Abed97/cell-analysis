'use strict';
// Western blots page (a tool, no experiment needed): draw a box around a row of bands, the app cuts it into
// lanes and measures each band's volume (blots.py); targets are divided by the loading control and shown
// relative to a reference lane, as a table and a bar chart per protein. The analysis saves itself next to
// the image ("<image> blot analysis/").

const WB_COLORS = ['#7AB0FF', '#C59BFF', '#5FD4C4', '#F27FB2', '#B8C46A'];
const WB_LC = '#F59E5B';
const WB_BG = { baseline: 'Lane baseline (like ImageJ)', edges: 'Box edges', none: 'None (already corrected)' };

function wbState() { return S.wb || (S.wb = { res: null, img: 0, draw: null, drag: null, ver: 0, timer: null }); }
function wbColor(spec, i) {
  const r = spec.rows[i];
  if (r.role === 'loading') return WB_LC;
  return WB_COLORS[spec.rows.slice(0, i).filter((x) => x.role !== 'loading').length % WB_COLORS.length];
}
function wbHead(right = '') {
  return `<div class="head"><div class="title"><span class="eyebrow">Tool · no experiment needed</span><h1>Western blots</h1></div>${right}</div>`;
}

const WB_FILE_HELP = `<div class="info" style="align-items:flex-start">${ICON.info}<div><strong>The best file:</strong> the original 16-bit TIFF from the imager, exported without contrast or brightness changes (Bio-Rad Image Lab: File › Export › Export for Analysis; LI-COR, iBright and others: export the 16-bit TIFF).
  Use the longest exposure in which no band is saturated. Avoid JPEGs, PNG screenshots and pictures copied into PowerPoint: they change or cut off the pixel values the measurement depends on. Scanned film can be measured, but film saturates easily, so trust it less. The loading control can be on the same image or a separate exposure.</div></div>`;

async function renderBlots() {
  const W = wbState();
  if (!W.res) {
    main.innerHTML = wbHead() + `<p class="muted" style="max-width:900px;margin:-6px 0 16px">Measure the bands of a western blot, divide each lane by its loading control (β-actin, GAPDH, tubulin, total protein…) and get a graph of every lane.</p>
      <section class="card"><div class="card-head"><div><h2>Open a blot image</h2><p>Your analysis is saved by itself in a folder next to the image, so opening the same image again brings it back.</p></div></div>
      ${WB_FILE_HELP}
      <div style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn primary" id="wb-open">${ICON.folder} Open a blot image…</button><button class="btn" id="wb-demo">Try an example blot</button></div></section>`;
    $('#wb-open').onclick = () => wbOpen();
    $('#wb-demo').onclick = () => wbOpen({ demo: true });
    return;
  }
  const res = W.res, spec = res.spec;
  W.img = Math.min(W.img, spec.images.length - 1);
  const im = spec.images[W.img], info = res.images[W.img];
  const f = info.factor, pw = Math.round(info.width / f), ph = Math.round(info.height / f);
  const rowOpts = (sel) => spec.images.map((x, k) => `<option value="${k}" ${sel === k ? 'selected' : ''}>${esc(res.images[k].name)}</option>`).join('');
  const rows = spec.rows.map((r, i) => `<div class="wb-row${W.draw === i ? ' drawing' : ''}">
      <div class="wb-line"><span class="wb-sw" style="background:${wbColor(spec, i)}" aria-hidden="true"></span>
        <input class="input" data-rname="${i}" value="${esc(r.name)}" aria-label="Name of band row ${i + 1}">
        ${spec.rows.length > 1 ? `<button class="icon-btn" data-rm="${i}" aria-label="Remove ${esc(r.name)}" title="Remove">${ICON.x}</button>` : ''}</div>
      <div class="wb-line" style="padding-left:20px"><select class="input" data-role="${i}" aria-label="What ${esc(r.name)} is"><option value="target" ${r.role === 'target' ? 'selected' : ''}>Protein</option><option value="loading" ${r.role === 'loading' ? 'selected' : ''}>Loading control</option></select>
        ${spec.images.length > 1 ? `<select class="input" data-rimg="${i}" aria-label="Image of ${esc(r.name)}">${rowOpts(r.image)}</select>` : ''}
        <button class="btn sm" data-draw="${i}" aria-pressed="${W.draw === i}">${W.draw === i ? 'Drawing…' : r.rect ? 'Redraw box' : 'Draw box'}</button></div></div>`).join('');
  const drawing = W.draw != null ? spec.rows[W.draw] : null;
  const hint = drawing ? `Drag across the image to draw a box around the <strong>${esc(drawing.name)}</strong> bands: all ${spec.lanes} lanes, with a little empty membrane above and below.`
    : 'Drag a box to move it, or its corners to resize it. The dashed boxes are the lanes measured.';
  main.innerHTML = wbHead(`<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="wb-reveal">${ICON.folder} Show in Finder</button><button class="btn" id="wb-open">Open another blot…</button></div>`) +
    `<section class="card"><div class="wb-grid">
      <div class="wb-left">
        ${spec.images.length > 1 ? `<div class="seg" role="group" aria-label="Image shown">${spec.images.map((x, k) => `<button type="button" data-img="${k}" aria-pressed="${k === W.img}">${esc(res.images[k].name)}</button>`).join('')}</div>` : ''}
        <div class="wb-stage" id="wb-stage"><img id="wb-img" src="/api/blot_image?i=${W.img}&rot=${im.rotation}&v=${W.ver}" alt="Blot image ${esc(info.name)}" width="${pw}" height="${ph}" draggable="false">
          <svg id="wb-ov" viewBox="0 0 ${pw} ${ph}" preserveAspectRatio="none" class="${W.draw != null ? 'drawing' : ''}" aria-hidden="true"></svg></div>
        <p class="small" id="wb-hint" style="margin:8px 0 0">${hint}</p>
        <div class="wb-tools">
          <label class="small">Straighten <input type="range" id="wb-rot" min="-10" max="10" step="0.1" value="${im.rotation}" aria-label="Straighten the image, degrees"> <span class="mono" id="wb-rot-v">${num(im.rotation, 1)}°</span></label>
          <label class="small"><input type="checkbox" id="wb-inv" ${info.inverted ? 'checked' : ''}> Dark bands on a light background${im.invert === 'auto' ? ' <span class="muted">(detected)</span>' : ''}</label>
          <button class="btn sm" id="wb-add-img">Add another image…</button>
        </div>
        <p class="small muted" style="margin:6px 0 0">${esc(info.name)} · ${info.width}×${info.height} · ${info.bits}-bit${info.lossy ? ' JPEG' : ''}</p>
      </div>
      <div class="wb-right">
        <h3>Lanes</h3>
        <div class="setrow"><div class="lbl"><label for="wb-n">Number of lanes</label></div><input type="number" class="input" id="wb-n" min="1" max="40" value="${spec.lanes}" style="flex:0 0 90px"></div>
        <div class="wb-names">${spec.names.map((nm, i) => `<label class="wb-name"><span class="muted small mono">${i + 1}</span><input class="input" data-name="${i}" value="${esc(nm)}" aria-label="Name of lane ${i + 1}"></label>`).join('')}</div>
        <div class="setrow"><div class="lbl"><label for="wb-ref">Set to 1.0</label><span>The other lanes are shown relative to it (usually the control).</span></div><select class="input" id="wb-ref" style="flex:0 1 160px">${spec.names.map((nm, i) => `<option value="${i}" ${spec.reference === i ? 'selected' : ''}>${i + 1} · ${esc(nm)}</option>`).join('')}</select></div>
        <h3 style="margin-top:8px">Bands</h3>
        ${rows}
        <div><button class="btn sm" id="wb-add-row">${ICON.plus} Add a protein</button></div>
        <h3 style="margin-top:8px">Measurement</h3>
        <div class="setrow"><div class="lbl"><label for="wb-bg">Background</label><span>Lane baseline: a line under each band between the empty membrane above and below it, as in ImageJ.</span></div><select class="input" id="wb-bg" style="flex:0 1 240px">${Object.entries(WB_BG).map(([k, t]) => `<option value="${k}" ${spec.background === k ? 'selected' : ''}>${t}</option>`).join('')}</select></div>
        <label class="small"><input type="checkbox" id="wb-center" ${spec.center ? 'checked' : ''}> Centre each lane on its band</label>
        <label class="small">Lane width <input type="range" id="wb-lw" min="0.4" max="1" step="0.05" value="${spec.lane_width}"> <span class="mono" id="wb-lw-v">${Math.round(spec.lane_width * 100)}%</span></label>
      </div></div></section>
    <div id="wb-results">${wbResultsHTML()}</div>`;
  wbDrawOverlay();
  const img = $('#wb-img');
  img.onload = wbDrawOverlay;
  wbBind();
}

function wbResultsHTML() {
  const res = S.wb.res, spec = res.spec;
  const warn = res.warnings.length ? `<div class="info" style="align-items:flex-start">${ICON.warn}<div>${res.warnings.map((w) => `<div>${esc(w)}</div>`).join('')}</div></div>` : '';
  if (!res.results.length) {
    return `<section class="card"><h2>Results</h2>${warn}<p class="muted">Draw a box around the target protein’s bands and one around the loading control’s; the measurements and the graph appear here.</p></section>`;
  }
  const ref = spec.names[spec.reference];
  const big = (v) => (v == null ? '–' : Math.round(v).toLocaleString());
  const parts = res.results.map((t, k) => {
    const chart = wbChart(t, spec, k);
    return `<div class="wb-res"><div class="card-head"><div><h3 style="font-size:15px;color:var(--text)">${esc(t.name)}</h3></div>
        <button class="btn sm" data-wbsave="${k}">${ICON.down} Save ${figFilesLabel()}</button></div>
      <div class="wb-chart" id="wb-chart-${k}">${chart}</div>
      <div class="tablewrap"><table class="tbl"><thead><tr><th>Lane</th><th style="text-align:right">${esc(t.name)}</th>${t.normalised ? '<th style="text-align:right">Loading control</th><th style="text-align:right">Ratio</th>' : ''}<th style="text-align:right">Relative to ${esc(ref)}</th></tr></thead><tbody>
      ${t.lanes.map((x) => `<tr><td>${x.lane + 1} · ${esc(x.name)}</td><td class="mono" style="text-align:right">${big(x.target)}</td>${t.normalised ? `<td class="mono" style="text-align:right">${big(x.loading)}</td><td class="mono" style="text-align:right">${x.ratio == null ? '–' : x.ratio.toPrecision(3)}</td>` : ''}<td class="mono" style="text-align:right"><strong>${x.relative == null ? '–' : x.relative.toFixed(2)}</strong></td></tr>`).join('')}</tbody></table></div></div>`;
  }).join('');
  return `<section class="card"><div class="card-head"><div><h2>Results</h2><p>Volume: each band’s summed intensity above background. ${res.results[0].normalised ? `Ratio: protein ÷ loading control in the same lane, then shown relative to lane ${esc(ref)} (= 1.0).` : `Not yet divided by a loading control; shown relative to lane ${esc(ref)}.`}</p></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">${rasterChooser()}<button class="btn" id="wb-csv">${ICON.down} Save as CSV</button></div></div>
    ${warn}${parts}
    <p class="small muted" style="margin:0">Saved by itself in “${esc(res.folder.split('/').pop())}” next to the image. One blot is one replicate: repeat with each biological replicate before comparing conditions.</p></section>`;
}

function wbChart(t, spec, k) {
  const n = t.lanes.length, ref = spec.names[spec.reference];
  const long = spec.names.some((s) => s.length > 6);
  const band = 56, L = 70, R = 20, T = 34, B = long ? 92 : 48, ph = 220;
  const Wd = Math.max(320, L + R + n * band), Hd = T + ph + B;
  const vals = t.lanes.map((x) => x.relative);
  const { ymax, ticks } = niceTicks(Math.max(1, ...vals.filter((v) => v != null)) * 1.12, 4);
  const sy = (v) => T + ph - (v / ymax) * ph;
  const x0 = L;
  let s = svgOpen(Wd, Hd, `${t.name} per lane, relative to ${ref}`);
  s += `<text x="${L}" y="18" font-size="13" font-weight="bold" fill="#000">${esc(t.name)}</text>`;
  s += yAxis(L, T, T + ph, ticks, sy, (v) => (+v.toFixed(2)).toString());
  s += `<path d="M${L} ${T + ph}H${L + n * band}" stroke="#000"/>`;
  if (1 <= ymax) s += `<path d="M${L} ${r1(sy(1))}H${L + n * band}" stroke="#888" stroke-dasharray="4 3"/>`;
  t.lanes.forEach((x, i) => {
    const cx = x0 + (i + 0.5) * band, bw = band * 0.62;
    if (x.relative != null) {
      const y = sy(x.relative);
      s += `<rect x="${r1(cx - bw / 2)}" y="${r1(y)}" width="${r1(bw)}" height="${r1(T + ph - y)}" fill="${i === spec.reference ? '#9AA9BE' : '#4F72A8'}"/>`;
      s += `<text x="${r1(cx)}" y="${r1(y - 5)}" font-size="10" text-anchor="middle" fill="#000">${x.relative.toFixed(2)}</text>`;
    }
    const nm = esc(shortName(x.name, 18));
    s += long ? `<text transform="translate(${r1(cx + 3)} ${T + ph + 12}) rotate(-40)" font-size="11" text-anchor="end" fill="#000">${nm}</text>`
      : `<text x="${r1(cx)}" y="${T + ph + 16}" font-size="11" text-anchor="middle" fill="#000">${nm}</text>`;
  });
  const yl = t.normalised ? `${t.name} / loading control` : t.name;
  s += `<text transform="translate(16 ${T + ph / 2}) rotate(-90)" font-size="11" text-anchor="middle" fill="#000">${esc(shortName(yl, 34))} (${esc(shortName(ref, 10))} = 1)</text>`;
  return s + '</svg>';
}

// ---------------------------------------------------------------- the image and its boxes
// preview pixels per screen pixel (labels and handles keep their size on screen at any zoom)
function wbUnit() {
  const svg = $('#wb-ov'), img = $('#wb-img');
  const shown = img ? img.getBoundingClientRect().width : 0;
  return shown > 20 ? svg.viewBox.baseVal.width / shown : 1;
}

function wbDrawOverlay() {
  const W = S.wb, svg = $('#wb-ov');
  if (!svg) return;
  const res = W.res, spec = res.spec, f = res.images[W.img].factor;
  const u = wbUnit();
  let s = '';
  spec.rows.forEach((r, i) => {
    if (r.image !== W.img) return;
    const live = W.drag && W.drag.row === i ? W.drag.rect : null;
    const rect = live || (r.rect && r.rect.map((v) => v / f));
    if (!rect) return;
    const [x0, y0, x1, y1] = rect, col = wbColor(spec, i);
    s += `<rect class="wb-box" data-box="${i}" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" fill="rgba(0,0,0,0.001)" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke"/>`;
    const meas = !live && res.rows[i] && res.rows[i].lanes;
    if (meas) {
      meas.forEach((ln, k) => {
        s += `<rect x="${ln.x0 / f}" y="${y0}" width="${(ln.x1 - ln.x0) / f}" height="${y1 - y0}" fill="none" stroke="${col}" stroke-width="1" stroke-dasharray="4 3" vector-effect="non-scaling-stroke" pointer-events="none"/>`;
        s += `<text x="${(ln.x0 + ln.x1) / 2 / f}" y="${y0 - 4}" font-size="${12 * u}" text-anchor="middle" fill="${col}" pointer-events="none">${k + 1}</text>`;
        if (ln.saturated >= 3) s += `<rect x="${ln.x0 / f}" y="${y1 + 2 * u}" width="${(ln.x1 - ln.x0) / f}" height="${3 * u}" fill="#E5486E" pointer-events="none"/>`;
      });
    }
    const hs = 9 * u;
    [['nw', x0, y0], ['ne', x1, y0], ['sw', x0, y1], ['se', x1, y1]].forEach(([h, x, y]) => {
      s += `<rect class="wb-h" data-h="${i}:${h}" x="${x - hs / 2}" y="${y - hs / 2}" width="${hs}" height="${hs}" fill="${col}" stroke="#000" stroke-width="1" vector-effect="non-scaling-stroke"/>`;
    });
  });
  if (W.drag && W.drag.row != null && W.drag.mode === 'new') {
    const [x0, y0, x1, y1] = W.drag.rect;
    s += `<rect x="${Math.min(x0, x1)}" y="${Math.min(y0, y1)}" width="${Math.abs(x1 - x0)}" height="${Math.abs(y1 - y0)}" fill="none" stroke="${wbColor(spec, W.drag.row)}" stroke-width="2" stroke-dasharray="6 4" vector-effect="non-scaling-stroke"/>`;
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

function wbBindStage() {
  const W = S.wb, svg = $('#wb-ov');
  if (!svg) return;
  svg.onpointerdown = (ev) => {
    const spec = W.res.spec, f = W.res.images[W.img].factor;
    const p = wbPoint(ev);
    const h = ev.target.dataset && ev.target.dataset.h;
    const box = ev.target.dataset && ev.target.dataset.box;
    if (W.draw != null) {
      W.drag = { mode: 'new', row: W.draw, start: p, rect: [p[0], p[1], p[0], p[1]] };
    } else if (h) {
      const [i, corner] = h.split(':');
      W.drag = { mode: 'resize', row: +i, corner, rect: spec.rows[+i].rect.map((v) => v / f) };
    } else if (box != null) {
      W.drag = { mode: 'move', row: +box, start: p, orig: spec.rows[+box].rect.map((v) => v / f) };
      W.drag.rect = W.drag.orig.slice();
    } else return;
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
    } else {
      const r = d.rect;
      if (d.corner.includes('w')) r[0] = p[0]; else r[2] = p[0];
      if (d.corner.includes('n')) r[1] = p[1]; else r[3] = p[1];
    }
    wbDrawOverlay();
  };
  svg.onpointerup = () => {
    const d = W.drag;
    if (!d) return;
    W.drag = null;
    const spec = W.res.spec, f = W.res.images[W.img].factor;
    const [a, b, c, e] = d.rect;
    const rect = [Math.min(a, c), Math.min(b, e), Math.max(a, c), Math.max(b, e)];
    if (rect[2] - rect[0] < 6 || rect[3] - rect[1] < 4) { wbDrawOverlay(); return; }  // a click, not a box
    spec.rows[d.row].rect = rect.map((v) => Math.round(v * f));
    if (d.mode === 'new') {
      const next = spec.rows.findIndex((r, i) => i !== d.row && !r.rect && r.image === W.img);
      W.draw = next >= 0 ? next : null;
    }
    wbMeasure(true);
  };
}

function wbBind() {
  const W = S.wb, spec = W.res.spec;
  const re = (now = true) => wbMeasure(now);
  wbBindStage();
  $('#wb-open').onclick = () => wbOpen();
  $('#wb-reveal').onclick = () => api('reveal', { path: W.res.folder }).catch(fail);
  $$('[data-img]').forEach((b) => b.onclick = () => { W.img = +b.dataset.img; W.draw = null; renderBlots(); });
  const rot = $('#wb-rot');
  rot.oninput = () => { $('#wb-rot-v').textContent = num(+rot.value, 1) + '°'; };
  rot.onchange = () => { spec.images[W.img].rotation = +rot.value; W.ver++; re(); };
  $('#wb-inv').onchange = (ev) => { spec.images[W.img].invert = ev.target.checked; re(); };
  $('#wb-add-img').onclick = async () => {
    try {
      const r = await api('blot_add_image', { spec });
      if (r.ok) { W.res = r; W.img = r.spec.images.length - 1; renderBlots(); }
    } catch (err) { fail(err); }
  };
  $('#wb-n').onchange = (ev) => { spec.lanes = clamp(parseInt(ev.target.value, 10) || 1, 1, 40); re(); };
  $$('[data-name]').forEach((el) => el.onchange = () => { spec.names[+el.dataset.name] = el.value.trim() || String(+el.dataset.name + 1); re(); });
  $('#wb-ref').onchange = (ev) => { spec.reference = +ev.target.value; re(); };
  $$('[data-rname]').forEach((el) => el.onchange = () => { spec.rows[+el.dataset.rname].name = el.value.trim() || 'Protein'; re(); });
  $$('[data-role]').forEach((el) => el.onchange = () => { spec.rows[+el.dataset.role].role = el.value; re(); });
  $$('[data-rimg]').forEach((el) => el.onchange = () => { const i = +el.dataset.rimg; spec.rows[i].image = +el.value; spec.rows[i].rect = null; W.img = +el.value; W.draw = i; re(); });
  $$('[data-draw]').forEach((b) => b.onclick = () => {
    const i = +b.dataset.draw;
    W.draw = W.draw === i ? null : i;
    if (W.draw != null) W.img = spec.rows[i].image;
    renderBlots();
  });
  $$('[data-rm]').forEach((b) => b.onclick = () => { spec.rows.splice(+b.dataset.rm, 1); W.draw = null; re(); });
  $('#wb-add-row').onclick = () => {
    const k = spec.rows.filter((r) => r.role === 'target').length + 1;
    spec.rows.push({ name: `Protein ${k}`, role: 'target', image: W.img, rect: null });
    W.draw = spec.rows.length - 1;
    re();
  };
  $('#wb-bg').onchange = (ev) => { spec.background = ev.target.value; re(); };
  $('#wb-center').onchange = (ev) => { spec.center = ev.target.checked; re(); };
  const lw = $('#wb-lw');
  lw.oninput = () => { $('#wb-lw-v').textContent = Math.round(lw.value * 100) + '%'; };
  lw.onchange = () => { spec.lane_width = +lw.value; re(); };
  wbBindResults();
}

function wbBindResults() {
  const W = S.wb;
  const csv = $('#wb-csv');
  if (csv) csv.onclick = async () => {
    try { const r = await api('blot_export', { spec: W.res.spec }); toast('Saved the band intensities as CSV.', { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 }); } catch (err) { fail(err); }
  };
  $$('[data-wbsave]').forEach((b) => b.onclick = async () => {
    const k = +b.dataset.wbsave, t = W.res.results[k];
    const el = $(`#wb-chart-${k} svg`);
    if (!el) return;
    const svgText = el.outerHTML;
    let png = null;
    try { png = await svgToPng(svgText); } catch (e) { /* SVG still saved */ }
    try {
      const r = await api('blot_save_figure', { name: `${t.name} per lane`, svg: '<?xml version="1.0" encoding="UTF-8"?>\n' + svgText, png, raster: figRaster() });
      toast(`Saved “${t.name} per lane” (${figFilesLabel()}).`, { action: { label: 'Show in Finder', fn: () => api('reveal', { path: r.path }).catch(fail) }, ms: 12000 });
    } catch (err) { fail(err); }
  });
  bindRasterChooser(() => { const box = $('#wb-results'); if (box) { box.innerHTML = wbResultsHTML(); wbBindResults(); } });
}

async function wbMeasure(full = true) {
  const W = S.wb;
  try {
    W.res = await api('blot_measure', { spec: W.res.spec });
    if (W.draw != null && W.draw >= W.res.spec.rows.length) W.draw = null;
    if (full) renderBlots();
  } catch (err) { fail(err); }
}

async function wbOpen(opts = {}) {
  const W = wbState();
  try {
    const r = await api(opts.demo ? 'blot_demo' : 'blot_open', {});
    if (!r.ok) return;
    W.res = r; W.img = 0; W.ver++;
    const empty = r.spec.rows.findIndex((x) => !x.rect);
    W.draw = empty >= 0 ? empty : null;
    renderBlots();
  } catch (err) { fail(err); }
}
