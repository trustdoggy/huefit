/* HueFit front-end — vanilla JS, no dependencies. */
(() => {
  'use strict';

  const BOOT = window.HUEFIT_BOOT || {};
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const STORE_KEY = 'huefit.looks.v1';

  const state = {
    seasons: [],
    seasonById: {},
    session: null,
    seasonId: null,
    photoUrl: null, // display URL of the original photo (blob: or sample path)
    photoFile: null,
    items: [],
    filter: 'All',
    looks: loadLooks(),
    status: null,
    active: null, // { item, tryonId, timer, startedAt, phraseTimer, reqSeq }
  };

  // ------------------------------------------------------------------ utils
  function loadLooks() {
    try {
      const raw = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
      return Array.isArray(raw) ? raw : [];
    } catch {
      return [];
    }
  }
  function saveLooks() {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(state.looks.slice(0, 24)));
    } catch { /* storage may be unavailable */ }
  }
  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function price(n) { return '$' + Number(n).toLocaleString('en-US'); }
  function matchClass(score) { return score >= 75 ? 'in' : score >= 52 ? 'near' : 'off'; }
  function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

  async function api(path, options = {}) {
    let resp;
    try {
      resp = await fetch(path, options);
    } catch {
      return { ok: false, status: 0, data: { code: 'NETWORK_ERROR', message: 'We couldn’t reach the server. Check your connection and try again.' } };
    }
    let data = null;
    try { data = await resp.json(); } catch { data = null; }
    return { ok: resp.ok && data && data.ok !== false, status: resp.status, data: data || {} };
  }

  // ------------------------------------------------------------------ views
  function showView(name) {
    $$('.view').forEach((v) => { v.hidden = v.dataset.view !== name; });
    $$('.step').forEach((b) => {
      if (b.dataset.goto === name) b.setAttribute('aria-current', 'step');
      else b.removeAttribute('aria-current');
    });
    updateNav();
    window.scrollTo(0, 0);
    const heading = $(`#view-${name} h1`);
    if (heading) heading.setAttribute('tabindex', '-1');
  }

  function updateNav() {
    $$('.step').forEach((b) => {
      const g = b.dataset.goto;
      if (g === 'profile' || g === 'edit') b.disabled = !state.session;
      if (g === 'photo') b.disabled = false;
      if (g === 'looks') b.disabled = false;
    });
    const cnt = $('#lookCount');
    if (state.looks.length) { cnt.hidden = false; cnt.textContent = String(state.looks.length); }
    else cnt.hidden = true;
  }

  function showStage(which) {
    $('#stageProgress').hidden = which !== 'progress';
    $('#stageResult').hidden = which !== 'result';
    $('#stageError').hidden = which !== 'error';
  }

  // ------------------------------------------------------------------ boot
  async function init() {
    wireStaticEvents();
    renderSamples();
    renderShowcase();
    await loadSeasons();
    await loadStatus();
    updateNav();
    renderLooks();
  }

  async function loadStatus() {
    const r = await api('/api/status');
    const chip = $('#statusChip');
    if (!r.ok) { chip.textContent = ''; return; }
    state.status = r.data;
    if (r.data.live) {
      chip.innerHTML = `<span class="live-dot"></span>Live · ${r.data.liveRemaining} of ${r.data.liveTryonLimit} demo try-ons left`;
      chip.classList.remove('mock');
    } else if (r.data.mode === 'static') {
      chip.innerHTML = `<span class="live-dot"></span>Static demo · colour analysis in your browser`;
      chip.classList.add('mock');
    } else {
      chip.innerHTML = `<span class="live-dot"></span>Offline demo mode · mock try-on`;
      chip.classList.add('mock');
    }
  }

  async function loadSeasons() {
    const r = await api('/api/seasons');
    if (!r.ok) return;
    state.seasons = r.data.seasons;
    state.seasonById = Object.fromEntries(state.seasons.map((s) => [s.id, s]));
    // hero swatches: Deep Autumn as a taste of the palettes
    const hero = state.seasonById['deep-autumn'];
    if (hero) {
      $('#heroSwatches').innerHTML = hero.anchors.slice(0, 8)
        .map((a) => `<span class="dot" style="background:${esc(a.hex)}" title="${esc(a.name)}"></span>`).join('');
    }
    const sel = $('#seasonSelect');
    sel.innerHTML = state.seasons.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('');
    renderSeasonGrid();
  }

  function renderSamples() {
    const grid = $('#sampleGrid');
    const samples = BOOT.samples || [];
    grid.innerHTML = samples.map((s) => `
      <button type="button" class="sample-btn" data-sample="${esc(s.id)}">
        <img src="${esc(s.image)}" alt="${esc(s.label)} — ${esc(s.note)}">
        <span><strong>${esc(s.label)}</strong><span>${esc(s.note)}</span></span>
      </button>`).join('');
    $$('.sample-btn', grid).forEach((btn) => btn.addEventListener('click', () => startSampleSession(btn.dataset.sample)));
  }

  function renderShowcase() {
    const list = BOOT.showcase || [];
    const section = $('#showcaseSection');
    if (!list.length) { section.hidden = true; return; }
    section.hidden = false;
    $('#showcaseGrid').innerHTML = list.map((s) => `
      <li>
        <figure>
          <img src="${esc(s.image)}" alt="${esc(s.alt || s.title)}" loading="lazy">
          <span class="real-tag">Clothsy AI · live result</span>
          <figcaption><strong>${esc(s.title)}</strong>${esc(s.subtitle || '')}</figcaption>
        </figure>
      </li>`).join('');
  }

  // ------------------------------------------------------------------ photo step
  function wireStaticEvents() {
    $$('.step').forEach((b) => b.addEventListener('click', () => { if (!b.disabled) showView(b.dataset.goto); }));
    $('#heroStart').addEventListener('click', () => showView('photo'));

    const input = $('#photoInput');
    const dz = $('#dropzone');
    input.addEventListener('change', () => onPhotoPicked(input.files && input.files[0]));
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('dragover'); }));
    dz.addEventListener('drop', (e) => {
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) onPhotoPicked(f);
    });
    $('#consentBox').addEventListener('change', updatePhotoSubmit);
    $('#photoForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!state.photoFile || !$('#consentBox').checked) return;
      await startUploadSession();
    });

    $('#toEdit').addEventListener('click', () => showView('edit'));
    $('#seasonSelect').addEventListener('change', (e) => chooseSeason(e.target.value));
    $('#filters').addEventListener('click', (e) => {
      const chip = e.target.closest('.chip');
      if (!chip) return;
      state.filter = chip.dataset.cat;
      renderFilters();
      renderCatalog();
    });
    $('#catalog').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-tryon]');
      if (!btn) return;
      const item = state.items.find((i) => i.id === btn.dataset.tryon);
      if (item) openTryon(item);
    });

    // dialog
    const dialog = $('#tryonDialog');
    $('#dialogClose').addEventListener('click', closeDialog);
    dialog.addEventListener('click', (e) => { if (e.target === dialog) closeDialog(); });
    dialog.addEventListener('close', stopTryonLoops);
    $('#tryAnother').addEventListener('click', closeDialog);
    $('#addToBoard').addEventListener('click', addCurrentToBoard);
    $('#retryTryon').addEventListener('click', () => { if (state.active) startTryon(state.active.item); });
    $('#errorReupload').addEventListener('click', () => { closeDialog(); resetPhotoStep(); showView('photo'); });
    $('#seeExamples').addEventListener('click', () => {
      closeDialog();
      showView('edit');
      setTimeout(() => { const s = $('#showcaseSection'); if (s && !s.hidden) s.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 60);
    });
    const range = $('#compareRange');
    range.addEventListener('input', () => {
      $('#compare').style.setProperty('--pos', range.value + '%');
    });

    $('#looksToEdit').addEventListener('click', () => showView('edit'));
    $('#clearLooks').addEventListener('click', () => {
      if (!state.looks.length) return;
      if (window.confirm('Clear your look board?')) { state.looks = []; saveLooks(); renderLooks(); updateNav(); }
    });
    $('#looksGrid').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-remove]');
      if (!btn) return;
      state.looks = state.looks.filter((l) => l.tryonId !== btn.dataset.remove);
      saveLooks(); renderLooks(); updateNav();
    });
  }

  function onPhotoPicked(file) {
    if (!file) return;
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
      $('#photoError').hidden = false;
      $('#photoError').textContent = 'Please choose a JPEG or PNG photo.';
      return;
    }
    $('#photoError').hidden = true;
    if (state.photoUrl && state.photoUrl.startsWith('blob:')) URL.revokeObjectURL(state.photoUrl);
    state.photoFile = file;
    state.photoUrl = URL.createObjectURL(file);
    const preview = $('#photoPreview');
    preview.src = state.photoUrl;
    preview.hidden = false;
    $('#dzEmpty').hidden = true;
    updatePhotoSubmit();
  }

  function updatePhotoSubmit() {
    $('#photoSubmit').disabled = !(state.photoFile && $('#consentBox').checked);
  }

  function resetPhotoStep() {
    state.photoFile = null;
    state.photoUrl = null;
    state.session = null;
    state.seasonId = null;
    $('#photoPreview').hidden = true;
    $('#photoPreview').removeAttribute('src');
    $('#dzEmpty').hidden = false;
    $('#consentBox').checked = false;
    $('#photoInput').value = '';
    $('#photoError').hidden = true;
    $('#photoStatus').textContent = '';
    updatePhotoSubmit();
  }

  async function startUploadSession() {
    const status = $('#photoStatus');
    const err = $('#photoError');
    err.hidden = true;
    status.textContent = 'Reading your colours…';
    $('#photoSubmit').disabled = true;
    const fd = new FormData();
    fd.append('photo', state.photoFile);
    fd.append('consent', 'true');
    await createSession(fd);
    if (state.session) updatePhotoSubmit();
    else { $('#photoSubmit').disabled = false; status.textContent = ''; }
  }

  async function startSampleSession(sampleId) {
    const err = $('#photoError');
    err.hidden = true;
    const sample = (BOOT.samples || []).find((s) => s.id === sampleId);
    const fd = new FormData();
    fd.append('sample', sampleId);
    fd.append('consent', 'true');
    showView('photo');
    $('#photoStatus').textContent = 'Reading the sample model’s colours…';
    const ok = await createSession(fd, sample);
    if (!ok) $('#photoStatus').textContent = '';
  }

  async function createSession(formData, sample) {
    const r = await api('/api/session', { method: 'POST', body: formData });
    if (!r.ok) {
      $('#photoError').hidden = false;
      $('#photoError').textContent = r.data.message || 'Something went wrong. Please try again.';
      return false;
    }
    state.session = r.data;
    state.seasonId = r.data.season.id;
    if (r.data.source === 'sample' && sample) state.photoUrl = sample.image;
    $('#photoStatus').textContent = '';
    renderProfile();
    showView('profile');
    await loadCatalog();
    return true;
  }

  // ------------------------------------------------------------------ profile
  function renderProfile() {
    const p = state.session.profile;
    const season = state.seasonById[state.seasonId];
    $('#seasonName').textContent = season.name;
    $('#seasonSummary').textContent = season.summary;
    $('#traitUndertone').textContent = p.undertone;
    $('#traitDepth').textContent = p.depth;
    $('#traitContrast').textContent = p.contrast;
    $('#traitSkinDot').style.background = p.skinHex || '#ccc';
    $('#traitSkinHex').textContent = p.skinHex || '—';
    const conf = p.confidence || 'medium';
    const over = p.overridden ? ' You chose this season yourself.' : '';
    $('#confidenceNote').textContent = `Estimated from your photo — confidence: ${conf}. Lighting changes everything, so you can override it any time.${over}`;
    $('#paletteRow').innerHTML = season.anchors.map((a) => `
      <li><span class="swatch" style="background:${esc(a.hex)}" title="${esc(a.hex)}"></span><small>${esc(a.name)}</small></li>`).join('');
    $('#seasonTip').textContent = 'Stylist tip — ' + season.tip;
    renderSeasonGrid();
    $('#seasonSelect').value = state.seasonId;
  }

  function renderSeasonGrid() {
    const grid = $('#seasonGrid');
    if (!grid) return;
    grid.innerHTML = state.seasons.map((s) => {
      const mini = s.anchors.slice(0, 5).map((a) => `<span style="background:${esc(a.hex)}"></span>`).join('');
      return `<button type="button" class="season-pick" data-season="${esc(s.id)}" aria-pressed="${s.id === state.seasonId}">
        <strong>${esc(s.name)}</strong><span class="mini" aria-hidden="true">${mini}</span></button>`;
    }).join('');
    $$('.season-pick', grid).forEach((b) => b.addEventListener('click', () => chooseSeason(b.dataset.season)));
  }

  async function chooseSeason(id) {
    if (!state.session || id === state.seasonId) return;
    const r = await api(`/api/session/${encodeURIComponent(state.session.sessionId)}/season`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ season: id }),
    });
    if (!r.ok) return;
    state.seasonId = id;
    state.session.profile = r.data.profile;
    state.session.season = r.data.season;
    renderProfile();
    await loadCatalog();
  }

  // ------------------------------------------------------------------ catalog
  async function loadCatalog() {
    const r = await api(`/api/catalog?season=${encodeURIComponent(state.seasonId)}`);
    if (!r.ok) return;
    state.items = r.data.items;
    state.filter = 'All';
    const season = state.seasonById[state.seasonId];
    $('#editSub').textContent = `Scored for ${season.name} — sorted by palette match. Tap “Try on” to see any piece on you.`;
    renderFilters();
    renderCatalog();
    renderQuotaNote();
  }

  function renderQuotaNote() {
    const note = $('#quotaNote');
    if (state.status && state.status.live) {
      note.hidden = false;
      note.textContent = `Live demo · ${state.status.liveRemaining} of ${state.status.liveTryonLimit} try-on slots left on this deployment — each live try-on spends one Clothsy AI credit.`;
    } else {
      note.hidden = true;
    }
  }

  function renderFilters() {
    const cats = ['All', ...Array.from(new Set(state.items.map((i) => i.category)))];
    $('#filters').innerHTML = cats.map((c) =>
      `<button type="button" class="chip" role="tab" aria-pressed="${c === state.filter}" data-cat="${esc(c)}">${esc(c)}</button>`).join('');
  }

  function renderCatalog() {
    const items = state.items.filter((i) => state.filter === 'All' || i.category === state.filter);
    $('#catalog').innerHTML = items.map((it) => {
      const m = it.match;
      const cls = matchClass(m.score);
      const dots = (it.palette || []).map((c) => `<span class="dot" style="background:${esc(c.hex)}" title="${esc(c.hex)}"></span>`).join('');
      const why = m.deltaE != null
        ? `Closest to ${esc(m.anchor)} · ΔE00 ${m.deltaE}`
        : '';
      return `<li class="item">
        <div class="item-media">
          <img src="${esc(it.image)}" alt="${esc(it.alt)}" loading="lazy">
          <span class="match-badge ${cls}">${m.score}% · ${esc(m.label)}</span>
        </div>
        <div class="item-body">
          <h3 class="item-name">${esc(it.name)}</h3>
          <p class="item-meta">${esc(it.colorName)} · ${price(it.price)} · ${esc(it.fabric)}</p>
          <p class="item-why">${why}</p>
          <div class="palette-dots" aria-label="Garment colours">${dots}</div>
          <div class="item-actions">
            <button type="button" class="btn btn-primary btn-sm" data-tryon="${esc(it.id)}">Try on</button>
          </div>
        </div>
      </li>`;
    }).join('');
  }

  // ------------------------------------------------------------------ try-on
  const PHRASES = [
    'Clothsy is draping the fabric around you…',
    'Stitching the seams…',
    'Checking the fit in the mirror…',
    'Adding the finishing touches…',
  ];

  function openTryon(item) {
    state.active = { item, tryonId: null, timer: null, phraseTimer: null, startedAt: 0, reqSeq: 0 };
    $('#dialogGarmentImg').src = item.image;
    $('#dialogGarmentImg').alt = item.alt;
    $('#dialogGarmentMatch').textContent = `${item.match.score}% palette match · ${item.match.label}`;
    $('#dialogTitle').textContent = item.name;
    $('#dialogGarmentPrice').textContent = `${item.colorName} · ${price(item.price)} · sizes ${item.sizes.join('–')}`;
    $('#dialogGarmentPalette').textContent = `Closest palette colour: ${item.match.anchor} (ΔE00 ${item.match.deltaE})`;
    showStage('progress');
    if (!$('#tryonDialog').open) $('#tryonDialog').showModal();
    startTryon(item);
  }

  function closeDialog() {
    const d = $('#tryonDialog');
    if (d.open) d.close();
    stopTryonLoops();
  }

  function stopTryonLoops() {
    if (!state.active) return;
    if (state.active.timer) clearInterval(state.active.timer);
    if (state.active.phraseTimer) clearInterval(state.active.phraseTimer);
    state.active.timer = null;
    state.active.phraseTimer = null;
  }

  function setProgress(stepIndex) {
    // steps: 1 photo ready, 2 queued, 3 creating, 4 finishing
    for (let i = 1; i <= 4; i++) {
      const el = $('#ps' + i);
      el.classList.toggle('done', i < stepIndex || stepIndex === 5);
      el.classList.toggle('active', i === stepIndex);
    }
  }

  function updateElapsed() {
    if (!state.active) return;
    const s = Math.max(0, Math.round((Date.now() - state.active.startedAt) / 1000));
    $('#stageMeta').textContent = `${s}s elapsed · most try-ons finish in under 30 seconds`;
  }

  async function startTryon(item) {
    if (!state.active) state.active = { item, tryonId: null, timer: null, phraseTimer: null, startedAt: 0, reqSeq: 0 };
    stopTryonLoops();
    showStage('progress');
    setProgress(2);
    $('#stageLine').textContent = 'Sending you to the studio…';
    $('#stageMeta').textContent = '0s elapsed';
    state.active.reqSeq += 1;
    const seq = state.active.reqSeq;

    if (!state.session) { showError('SESSION_NOT_FOUND', 'Please start again with your photo.'); return; }
    if (!state.session.imageReady) {
      showError('PHOTO_EXPIRED', 'We don’t have a usable photo for this session. Please upload your photo again.');
      return;
    }

    const requestId = 'hf-' + (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`);
    state.active.startedAt = Date.now();
    const r = await api('/api/tryons', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sessionId: state.session.sessionId, garmentId: item.id, requestId }),
    });
    if (seq !== state.active.reqSeq) return;
    if (!r.ok) { showError(r.data.code, r.data.message); return; }
    state.active.tryonId = r.data.tryonId;

    let phraseIdx = 0;
    state.active.phraseTimer = setInterval(() => {
      if (!state.active) return;
      phraseIdx = (phraseIdx + 1) % PHRASES.length;
      if ($('#ps3').classList.contains('active')) $('#stageLine').textContent = PHRASES[phraseIdx];
    }, 3800);
    updateElapsed();
    state.active.timer = setInterval(() => pollTryon(seq), 1200);
    pollTryon(seq);
  }

  async function pollTryon(seq) {
    if (!state.active || seq !== state.active.reqSeq) return;
    updateElapsed();
    const r = await api(`/api/tryons/${encodeURIComponent(state.active.tryonId)}`);
    if (!state.active || seq !== state.active.reqSeq) return;
    if (!r.ok) { showError(r.data.code, r.data.message); return; }
    const t = r.data;
    if (t.status === 'queued') {
      setProgress(2);
      $('#stageLine').textContent = 'Sending you to the studio…';
    } else if (t.status === 'processing' || t.status === 'starting') {
      setProgress(3);
      if (!state.active.phraseTimer) { /* phrase timer started in startTryon */ }
      if ($('#stageLine').textContent === 'Sending you to the studio…') $('#stageLine').textContent = PHRASES[0];
    } else if (t.status === 'success') {
      stopTryonLoops();
      setProgress(5);
      showResult(t);
    } else if (t.status === 'failed') {
      stopTryonLoops();
      showError(t.errorCode, t.message);
    }
  }

  function showResult(t) {
    showStage('result');
    if (state.active) state.active.resultUrl = t.resultUrl;
    $('#resultImg').src = t.resultUrl;
    $('#resultImg').alt = `AI-generated virtual try-on of you wearing the ${state.active.item.name}`;
    const before = $('#beforeImg');
    if (state.photoUrl) {
      before.src = state.photoUrl;
      before.alt = 'Your original photo before the try-on';
      before.hidden = false;
      $('#compareRange').hidden = false;
      $('#compare').style.setProperty('--pos', '35%');
      $('#compareRange').value = 35;
    } else {
      before.hidden = true;
      $('#compareRange').hidden = true;
      $('#compare').style.setProperty('--pos', '0%');
    }
    const btn = $('#addToBoard');
    const saved = state.looks.some((l) => l.tryonId === t.id);
    btn.disabled = saved;
    btn.textContent = saved ? 'Saved to look board ✓' : 'Add to look board';
    const created = Date.parse(t.createdAt || '');
    const finished = Date.parse(t.finishedAt || '');
    let meta = 'Powered by the Clothsy AI Virtual Try-On API · AI-labelled image';
    if (!Number.isNaN(created) && !Number.isNaN(finished) && finished >= created) {
      meta = `Powered by the Clothsy AI Virtual Try-On API · rendered in about ${Math.max(1, Math.round((finished - created) / 1000))}s · AI-labelled image`;
    }
    $('#resultMeta').textContent = meta;
  }

  function showError(code, message) {
    stopTryonLoops();
    showStage('error');
    const titles = {
      PHOTO_EXPIRED: 'This session needs a fresh photo',
      DEMO_LIMIT: 'Live demo slots are all used',
      NO_CREDITS: 'Live demo slots are all used',
      PHOTO_REJECTED: 'We need a clearer photo',
      IMAGE_REJECTED: 'We need a clearer photo',
      GARMENT_REJECTED: 'This piece can’t be tried on',
      STATIC_DEMO: 'Live AI try-on runs in the hosted app',
    };
    $('#errorTitle').textContent = titles[code] || 'We couldn’t finish that try-on';
    $('#errorMessage').textContent = message || 'Please try again. Failed try-ons are refunded automatically.';
    const noRetry = ['DEMO_LIMIT', 'NO_CREDITS', 'PHOTO_EXPIRED', 'STATIC_DEMO'].includes(code);
    $('#retryTryon').hidden = noRetry;
    $('#errorReupload').hidden = code !== 'PHOTO_EXPIRED';
    $('#seeExamples').hidden = !['DEMO_LIMIT', 'NO_CREDITS', 'STATIC_DEMO'].includes(code);
  }

  function addCurrentToBoard() {
    if (!state.active || !state.active.tryonId) return;
    const item = state.active.item;
    const tid = state.active.tryonId;
    if (state.looks.some((l) => l.tryonId === tid)) return;
    state.looks.unshift({
      tryonId: tid,
      resultUrl: state.active.resultUrl || '',
      garmentId: item.id,
      name: item.name,
      colorName: item.colorName,
      price: item.price,
      score: item.match.score,
      seasonId: state.seasonId,
      addedAt: new Date().toISOString(),
    });
    saveLooks();
    renderLooks();
    updateNav();
    loadStatus();
    const btn = $('#addToBoard');
    btn.disabled = true;
    btn.textContent = 'Saved to look board ✓';
  }

  // ------------------------------------------------------------------ looks
  function renderLooks() {
    const grid = $('#looksGrid');
    const empty = $('#looksEmpty');
    const harmony = $('#harmonyLine');
    if (!state.looks.length) {
      grid.innerHTML = '';
      empty.hidden = false;
      harmony.hidden = true;
      $('#looksSub').textContent = 'Pieces you’ve tried on, collected in one place.';
      return;
    }
    empty.hidden = true;
    const avg = Math.round(state.looks.reduce((a, l) => a + (l.score || 0), 0) / state.looks.length);
    const season = state.seasonById[state.seasonId] || state.seasonById[state.looks[0].seasonId];
    harmony.hidden = false;
    harmony.textContent = `${state.looks.length} ${state.looks.length === 1 ? 'look' : 'looks'} on your board · average palette match ${avg}%${season ? ` for ${season.name}` : ''}.`;
    $('#looksSub').textContent = 'Pieces you’ve tried on, collected in one place.';
    grid.innerHTML = state.looks.map((l) => `
      <li class="look">
        <img src="${esc(l.resultUrl || '')}" alt="AI-generated try-on: ${esc(l.name)}" loading="lazy">
        <div class="look-body">
          <strong>${esc(l.name)}</strong>
          <p class="fineprint">${esc(l.colorName)} · ${price(l.price)} · ${l.score}% palette match</p>
          <button type="button" class="btn btn-ghost btn-sm" data-remove="${esc(l.tryonId)}">Remove</button>
        </div>
      </li>`).join('');
  }

  init();
})();
