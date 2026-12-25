/* HueFit static demo backend.
 *
 * Runs the HueFit colour pipeline entirely in the browser and intercepts the
 * fetch() calls app.js makes to /api/* — no server, no API key, no network
 * calls beyond loading this site's own static files.
 *
 *   - 12-season portrait analysis in CIELAB (port of huefit/color.py)
 *   - garment palette scoring with CIEDE2000 against the season's anchors
 *   - "Try on" replays the three real Clothsy AI results that were generated
 *     with live Clothsy credits during the build (see static/data/live_results.json)
 *
 * A new AI try-on needs the server-side Clothsy API (see the hosted app /
 * Dockerfile in the repository).
 */
(() => {
  'use strict';

  // ======================================================================
  // Colour science — port of huefit/color.py (CIELAB D65, CIEDE2000)
  // ======================================================================
  const D65 = [0.95047, 1.0, 1.08883];

  function srgbToLinear(c) {
    c /= 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function rgbToLab(rgb) {
    const r = srgbToLinear(rgb[0]);
    const g = srgbToLinear(rgb[1]);
    const b = srgbToLinear(rgb[2]);
    const x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / D65[0];
    const y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / D65[1];
    const z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / D65[2];
    const eps = 216 / 24389;
    const kap = 24389 / 27;
    const f = (v) => (v > eps ? Math.cbrt(v) : (kap * v + 16) / 116);
    const fx = f(x);
    const fy = f(y);
    const fz = f(z);
    return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
  }

  function labToRgb(lab) {
    const L = lab[0], a = lab[1], b = lab[2];
    const fy = (L + 16) / 116;
    const fx = fy + a / 500;
    const fz = fy - b / 200;
    const eps = 216 / 24389;
    const kap = 24389 / 27;
    const inv = (f) => (f * f * f > eps ? f * f * f : (116 * f - 16) / kap);
    const x = inv(fx) * D65[0];
    const y = inv(fy) * D65[1];
    const z = inv(fz) * D65[2];
    let r = 3.2404542 * x - 1.5371385 * y - 0.4985314 * z;
    let g = -0.9692660 * x + 1.8760108 * y + 0.0415560 * z;
    let bb = 0.0556434 * x - 0.2040259 * y + 1.0572252 * z;
    const clip = (v) => Math.min(1, Math.max(0, v));
    const enc = (v) => (v <= 0.0031308 ? v * 12.92 : 1.055 * Math.pow(v, 1 / 2.4) - 0.055);
    return [enc(clip(r)) * 255, enc(clip(g)) * 255, enc(clip(bb)) * 255].map((v) => Math.round(v));
  }

  function rgbToHex(rgb) {
    return '#' + rgb.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('').toUpperCase();
  }

  function hexToRgb(value) {
    const v = String(value).trim().replace(/^#/, '');
    return [parseInt(v.slice(0, 2), 16), parseInt(v.slice(2, 4), 16), parseInt(v.slice(4, 6), 16)];
  }

  function hexToLab(value) {
    return rgbToLab(hexToRgb(value));
  }

  function ciede2000(lab1, lab2) {
    const L1 = lab1[0], a1 = lab1[1], b1 = lab1[2];
    const L2 = lab2[0], a2 = lab2[1], b2 = lab2[2];
    const rad = (d) => (d * Math.PI) / 180;
    const C1 = Math.hypot(a1, b1);
    const C2 = Math.hypot(a2, b2);
    const Cbar = (C1 + C2) / 2;
    const G = 0.5 * (1 - Math.sqrt(Math.pow(Cbar, 7) / (Math.pow(Cbar, 7) + Math.pow(25, 7))));
    const a1p = (1 + G) * a1;
    const a2p = (1 + G) * a2;
    const C1p = Math.hypot(a1p, b1);
    const C2p = Math.hypot(a2p, b2);
    const hp = (b, ap) => {
      if (b === 0 && ap === 0) return 0;
      const h = (Math.atan2(b, ap) * 180) / Math.PI;
      return h < 0 ? h + 360 : h;
    };
    const h1p = hp(b1, a1p);
    const h2p = hp(b2, a2p);
    const dLp = L2 - L1;
    const dCp = C2p - C1p;
    let dhp;
    if (C1p * C2p === 0) dhp = 0;
    else if (Math.abs(h2p - h1p) <= 180) dhp = h2p - h1p;
    else if (h2p - h1p > 180) dhp = h2p - h1p - 360;
    else dhp = h2p - h1p + 360;
    const dHp = 2 * Math.sqrt(C1p * C2p) * Math.sin(rad(dhp / 2));
    const Lbarp = (L1 + L2) / 2;
    const Cbarp = (C1p + C2p) / 2;
    let hbarp;
    if (C1p * C2p === 0) hbarp = h1p + h2p;
    else if (Math.abs(h1p - h2p) <= 180) hbarp = (h1p + h2p) / 2;
    else if (h1p + h2p < 360) hbarp = (h1p + h2p + 360) / 2;
    else hbarp = (h1p + h2p - 360) / 2;
    const T = 1
      - 0.17 * Math.cos(rad(hbarp - 30))
      + 0.24 * Math.cos(rad(2 * hbarp))
      + 0.32 * Math.cos(rad(3 * hbarp + 6))
      - 0.20 * Math.cos(rad(4 * hbarp - 63));
    const dtheta = 30 * Math.exp(-Math.pow((hbarp - 275) / 25, 2));
    const Rc = 2 * Math.sqrt(Math.pow(Cbarp, 7) / (Math.pow(Cbarp, 7) + Math.pow(25, 7)));
    const Sl = 1 + (0.015 * Math.pow(Lbarp - 50, 2)) / Math.sqrt(20 + Math.pow(Lbarp - 50, 2));
    const Sc = 1 + 0.045 * Cbarp;
    const Sh = 1 + 0.015 * Cbarp * T;
    const Rt = -Math.sin(rad(2 * dtheta)) * Rc;
    return Math.sqrt(
      Math.pow(dLp / Sl, 2) + Math.pow(dCp / Sc, 2) + Math.pow(dHp / Sh, 2)
      + Rt * (dCp / Sc) * (dHp / Sh),
    );
  }

  const round1 = (x) => Math.round(x * 10) / 10;
  const round3 = (x) => Math.round(x * 1000) / 1000;

  function median(values) {
    const a = values.slice().sort((p, q) => p - q);
    const n = a.length;
    if (!n) return 0;
    return n % 2 ? a[(n - 1) / 2] : (a[n / 2 - 1] + a[n / 2]) / 2;
  }

  // ======================================================================
  // Seasonal profile from a portrait photo — port of analyse_portrait()
  // ======================================================================
  function seasonFromTraits(undertone, depth, contrast) {
    if (undertone === 'warm') {
      if (depth === 'light') return 'light-spring';
      if (depth === 'deep') return 'deep-autumn';
      return contrast === 'low' ? 'soft-autumn' : 'warm-autumn';
    }
    if (undertone === 'cool') {
      if (depth === 'light') return 'light-summer';
      if (depth === 'deep') return contrast === 'high' ? 'deep-winter' : 'cool-winter';
      if (contrast === 'low') return 'soft-summer';
      if (contrast === 'high') return 'clear-winter';
      return 'cool-summer';
    }
    if (depth === 'light') return 'light-spring';
    if (depth === 'deep') return 'deep-autumn';
    return contrast === 'low' ? 'soft-summer' : 'soft-autumn';
  }

  // Lab arrays for one rectangular pixel region: returns {L, a, b, skin:[...indices]}
  function regionLabs(px, w, h, x0, x1, y0, y1) {
    const cols = x1 - x0;
    const rows = y1 - y0;
    const n = cols * rows;
    const Ls = new Float64Array(n), As = new Float64Array(n), Bs = new Float64Array(n);
    const skinL = [], skinA = [], skinB = [];
    let k = 0;
    for (let y = y0; y < y1; y++) {
      for (let x = x0; x < x1; x++) {
        const i = (y * w + x) * 4;
        const lab = rgbToLab([px[i], px[i + 1], px[i + 2]]);
        Ls[k] = lab[0]; As[k] = lab[1]; Bs[k] = lab[2];
        k++;
        const L = lab[0], a = lab[1], b = lab[2];
        const C = Math.hypot(a, b);
        const hue = (Math.atan2(b, a) * 180) / Math.PI;
        if (L >= 25 && L <= 85 && a >= 4 && a <= 30 && b >= 6 && b <= 34
            && C >= 8 && C <= 46 && hue >= 25 && hue <= 80) {
          skinL.push(L); skinA.push(a); skinB.push(b);
        }
      }
    }
    return { Ls, As, Bs, n, skinL, skinA, skinB };
  }

  function analysePortrait(img, seasons) {
    const ow = img.naturalWidth || img.width;
    const oh = img.naturalHeight || img.height;
    const scale = Math.min(1, 360 / Math.max(ow, oh));
    const w = Math.max(1, Math.round(ow * scale));
    const h = Math.max(1, Math.round(oh * scale));
    const canvas = document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, w, h);
    const px = ctx.getImageData(0, 0, w, h).data;

    const boxes = [
      [0.22, 0.78, 0.02, 0.36],
      [0.10, 0.90, 0.00, 0.55],
      [0.00, 1.00, 0.00, 0.70],
    ];
    let skinMed = null;
    let skinCount = 0;
    let regionPx = 1;
    for (const [bx0, bx1, by0, by1] of boxes) {
      const x0 = Math.floor(w * bx0), x1 = Math.floor(w * bx1);
      const y0 = Math.floor(h * by0), y1 = Math.floor(h * by1);
      regionPx = Math.max(1, (x1 - x0) * (y1 - y0));
      const reg = regionLabs(px, w, h, x0, x1, y0, y1);
      if (reg.skinL.length >= 60) {
        skinMed = [median(reg.skinL), median(reg.skinA), median(reg.skinB)];
        skinCount = reg.skinL.length;
        break;
      }
    }
    const foundSkin = skinMed !== null;
    if (!skinMed) {
      const all = regionLabs(px, w, h, 0, w, 0, h);
      skinMed = [median(all.Ls), median(all.As), median(all.Bs)];
      skinCount = 0;
    }
    const L = skinMed[0], a = skinMed[1], b = skinMed[2];
    const hueDeg = (a || b) ? (Math.atan2(b, a) * 180) / Math.PI : 0;
    const undertone = hueDeg >= 56 ? 'warm' : hueDeg <= 47 ? 'cool' : 'neutral';
    const depth = L >= 62 ? 'light' : L < 48 ? 'deep' : 'medium';

    // Hair: dark, low-chroma pixels in the top 22% of the photo.
    const topH = Math.floor(h * 0.22);
    const top = regionLabs(px, w, h, 0, w, 0, topH);
    const hairL = [];
    for (let i = 0; i < top.n; i++) {
      if (top.Ls[i] < 55 && Math.hypot(top.As[i], top.Bs[i]) < 18) hairL.push(top.Ls[i]);
    }
    let contrast = 'medium';
    let hairLuminance = null;
    if (hairL.length >= 40) {
      hairLuminance = median(hairL);
      const dl = Math.abs(L - hairLuminance);
      contrast = dl >= 38 ? 'high' : dl <= 22 ? 'low' : 'medium';
    }
    const seasonId = seasonFromTraits(undertone, depth, contrast);
    const season = seasons.find((s) => s.id === seasonId) || seasons[0];
    let confidence = 'low';
    if (foundSkin) confidence = skinCount >= 800 ? 'high' : skinCount >= 250 ? 'medium' : 'low';

    return {
      season: season.id,
      seasonName: season.name,
      confidence,
      undertone,
      depth,
      contrast,
      skinHex: rgbToHex(labToRgb(skinMed)),
      skinLab: [round1(L), round1(a), round1(b)],
      skinHue: round1(hueDeg),
      hairLuminance: hairLuminance === null ? null : round1(hairLuminance),
      skinCoverage: round3(skinCount / regionPx),
      overridden: false,
    };
  }

  // ======================================================================
  // Garment palette scoring — port of score_palette()
  // ======================================================================
  const MATCH_SIGMA = 16.0;

  function scorePalette(colors, seasonId, seasons) {
    const season = seasons.find((s) => s.id === seasonId) || seasons[0];
    const anchors = season.anchors.map((an) => [an.name, an.hex, hexToLab(an.hex)]);
    let totalW = 0;
    let acc = 0;
    const nearest = [];
    for (const c of colors) {
      let best = null;
      for (const [name, hex, alab] of anchors) {
        const d = ciede2000(c.lab, alab);
        if (best === null || d < best[0]) best = [d, name, hex];
      }
      const de = best[0];
      const s = 100 * Math.exp(-Math.pow(de / MATCH_SIGMA, 2));
      const wt = Number(c.share !== undefined ? c.share : 1);
      acc += s * wt;
      totalW += wt;
      nearest.push({
        garmentHex: c.hex,
        share: c.share || 0,
        anchor: best[1],
        anchorHex: best[2],
        deltaE: round1(de),
        score: Math.round(s),
      });
    }
    const score = totalW ? Math.round(acc / totalW) : 0;
    nearest.sort((x, y) => y.share - x.share);
    const top = nearest[0] || null;
    const label = score >= 75 ? 'In your palette' : score >= 52 ? 'Nearly there' : 'Off-palette';
    return {
      score,
      label,
      anchor: top ? top.anchor : null,
      anchorHex: top ? top.anchorHex : null,
      deltaE: top ? top.deltaE : null,
      details: nearest,
    };
  }

  // ======================================================================
  // Static API — answers the /api/* calls app.js makes
  // ======================================================================
  const realFetch = window.fetch ? window.fetch.bind(window) : null;
  let dataPromise = null;
  const db = { seasons: [], seasonsById: {}, collection: 'The Edit', currency: 'USD', items: [], palettes: {}, showcase: [], liveResults: {}, samples: [] };
  const session = { id: null, source: null, sampleId: null, profile: null };
  const tryons = new Map();

  function jsonResponse(obj, status = 200) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  async function getJSON(path) {
    const resp = await realFetch(path, { cache: 'no-store' });
    if (!resp.ok) throw new Error('Failed to load ' + path);
    return resp.json();
  }

  function loadData() {
    if (!dataPromise) {
      dataPromise = (async () => {
        const [seasons, catalog, palettes, showcase, liveResults] = await Promise.all([
          getJSON('static/data/seasons.json'),
          getJSON('static/data/catalog.json'),
          getJSON('static/data/garment_palettes.json'),
          getJSON('static/data/showcase.json'),
          getJSON('static/data/live_results.json'),
        ]);
        db.seasons = seasons;
        db.seasonsById = Object.fromEntries(seasons.map((s) => [s.id, s]));
        db.collection = catalog.collection;
        db.currency = catalog.currency;
        db.palettes = palettes;
        db.items = catalog.items.map((it) => ({
          id: it.id,
          name: it.name,
          price: it.price,
          currency: catalog.currency,
          category: it.category,
          colorName: it.colorName,
          description: it.description,
          fabric: it.fabric,
          sizes: it.sizes,
          image: 'static/' + String(it.image).replace(/^\//, ''),
          alt: it.alt,
          palette: ((palettes[it.id] || {}).palette || []).map((c) => ({ hex: c.hex, share: c.share })),
        }));
        db.showcase = (showcase.items || showcase || []).map((s) => ({
          ...s,
          image: 'static/' + String(s.image).replace(/^\//, ''),
        }));
        db.liveResults = liveResults;
      })();
    }
    return dataPromise;
  }

  function catalogFor(seasonId) {
    const items = db.items.map((it) => {
      const copy = { ...it };
      if (seasonId) {
        const pal = ((db.palettes[it.id] || {}).palette || []);
        copy.match = scorePalette(pal, seasonId, db.seasons);
      }
      return copy;
    });
    if (seasonId) items.sort((x, y) => y.match.score - x.match.score);
    return items;
  }

  function loadImage(src) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('image load failed'));
      img.src = src;
    });
  }

  async function handleSession(init) {
    const fd = init && init.body;
    if (!fd || typeof fd.get !== 'function') {
      return jsonResponse({ ok: false, code: 'BAD_REQUEST', message: 'Missing form data.' }, 400);
    }
    const consent = String(fd.get('consent') || '').trim().toLowerCase();
    if (!['1', 'true', 'yes', 'on'].includes(consent)) {
      return jsonResponse({
        ok: false, code: 'CONSENT_REQUIRED',
        message: 'Please confirm that the person in the photo is an adult who agrees to the photo being processed.',
      }, 400);
    }
    const sampleId = String(fd.get('sample') || '').trim();
    let source = 'upload';
    let img = null;
    let imageUrl = null;
    if (sampleId) {
      const s = db.samples.find((x) => x.id === sampleId);
      if (!s) return jsonResponse({ ok: false, code: 'UNKNOWN_SAMPLE', message: 'Unknown sample model.' }, 400);
      img = await loadImage(s.image);
      imageUrl = s.image;
      source = 'sample';
    } else {
      const file = fd.get('photo');
      if (!file) return jsonResponse({ ok: false, code: 'MISSING_PHOTO', message: 'Please choose a photo first.' }, 400);
      if (file.size > 12 * 1024 * 1024) {
        return jsonResponse({ ok: false, code: 'IMAGE_TOO_LARGE', message: 'The photo is too large. Please choose one under 12 MB.' }, 413);
      }
      if (!/^image\/(jpeg|png|webp)$/i.test(file.type || '')) {
        return jsonResponse({ ok: false, code: 'UNSUPPORTED_IMAGE', message: 'Please use a JPEG or PNG photo.' }, 400);
      }
      const url = URL.createObjectURL(file);
      try {
        img = await loadImage(url);
      } catch {
        URL.revokeObjectURL(url);
        return jsonResponse({ ok: false, code: 'UNSUPPORTED_IMAGE', message: 'This file could not be read as an image.' }, 400);
      }
      imageUrl = url;
    }
    let profile;
    try {
      profile = analysePortrait(img, db.seasons);
    } catch {
      return jsonResponse({ ok: false, code: 'UNSUPPORTED_IMAGE', message: 'This file could not be read as an image.' }, 400);
    }
    session.id = 'static-' + Math.random().toString(36).slice(2, 10);
    session.source = source;
    session.sampleId = sampleId || null;
    session.profile = profile;
    session.imageUrl = imageUrl;
    return jsonResponse({
      ok: true,
      sessionId: session.id,
      source,
      profile,
      season: db.seasonsById[profile.season],
      imageReady: true,
      imageExpiresAt: null,
      notice: null,
    }, 201);
  }

  async function handleTryonCreate(init) {
    let body = {};
    try { body = JSON.parse((init && init.body) || '{}'); } catch { body = {}; }
    const garmentId = body.garmentId;
    const item = db.items.find((i) => i.id === garmentId);
    if (!session.profile) {
      return jsonResponse({ ok: false, code: 'SESSION_NOT_FOUND', message: 'Session not found. Please upload your photo again.' }, 404);
    }
    if (!item) {
      return jsonResponse({ ok: false, code: 'UNKNOWN_GARMENT', message: 'Unknown garment.' }, 404);
    }
    const pairKey = (session.sampleId || '') + '|' + garmentId;
    const live = session.source === 'sample' ? db.liveResults[pairKey] : null;
    if (live) {
      const id = 'live-' + garmentId;
      if (!tryons.has(id)) {
        tryons.set(id, {
          id,
          garmentId,
          live,
          startedAt: Date.now(),
          createdAt: new Date().toISOString(),
        });
      } else {
        // restart the short progress animation on a retry
        tryons.get(id).startedAt = Date.now();
      }
      return jsonResponse({ ok: true, tryonId: id, status: 'queued' }, 202);
    }
    return jsonResponse({
      ok: false,
      code: 'STATIC_DEMO',
      message: 'This static demo runs the colour analysis in your browser and replays the three real Clothsy AI results from the build. New AI try-ons are generated by the Clothsy API in the hosted server deployment (Dockerfile included in the repository). See the example looks below.',
    });
  }

  function handleTryonGet(tid) {
    const t = tryons.get(tid);
    if (!t) return jsonResponse({ ok: false, code: 'NOT_FOUND', message: 'Try-on not found.' }, 404);
    const elapsed = (Date.now() - t.startedAt) / 1000;
    let status = 'queued';
    if (elapsed >= 0.8) status = 'processing';
    if (elapsed >= 2.6) status = 'success';
    return jsonResponse({
      ok: true,
      id: t.id,
      status,
      garmentId: t.garmentId,
      resultUrl: status === 'success' ? t.live.image : null,
      message: null,
      errorCode: null,
      aiLabel: true,
      createdAt: t.createdAt,
      finishedAt: status === 'success'
        ? new Date(t.startedAt + Math.round((t.live.seconds || 2.6) * 1000)).toISOString()
        : null,
    });
  }

  async function handleApi(path, query, init) {
    const method = ((init && init.method) || 'GET').toUpperCase();

    if (path === '/api/status') {
      return jsonResponse({
        ok: true, mode: 'static', live: false,
        liveTryonLimit: null, liveUsed: 0, liveRemaining: null,
        poweredBy: 'Clothsy AI Virtual Try-On API',
      });
    }
    if (path === '/api/seasons') {
      return jsonResponse({ ok: true, seasons: db.seasons });
    }
    if (path === '/api/catalog') {
      const seasonId = query.get('season');
      if (seasonId && !db.seasonsById[seasonId]) {
        return jsonResponse({ ok: false, code: 'UNKNOWN_SEASON', message: 'Unknown season id.' }, 400);
      }
      return jsonResponse({
        ok: true, collection: db.collection, currency: db.currency,
        season: seasonId || null, items: catalogFor(seasonId),
      });
    }
    if (path === '/api/showcase') {
      return jsonResponse({ ok: true, showcase: db.showcase });
    }
    if (path === '/api/session' && method === 'POST') {
      return handleSession(init);
    }
    const seasonMatch = path.match(/^\/api\/session\/([^/]+)\/season$/);
    if (seasonMatch && method === 'POST') {
      if (!session.profile) {
        return jsonResponse({ ok: false, code: 'SESSION_NOT_FOUND', message: 'Session not found. Please start again.' }, 404);
      }
      let body = {};
      try { body = JSON.parse((init && init.body) || '{}'); } catch { body = {}; }
      const season = db.seasonsById[body.season];
      if (!season) return jsonResponse({ ok: false, code: 'UNKNOWN_SEASON', message: 'Unknown season id.' }, 400);
      session.profile = { ...session.profile, season: season.id, seasonName: season.name, overridden: true };
      return jsonResponse({ ok: true, profile: session.profile, season });
    }
    if (path === '/api/tryons' && method === 'POST') {
      return handleTryonCreate(init);
    }
    const tryonMatch = path.match(/^\/api\/tryons\/([^/]+)$/);
    if (tryonMatch) return handleTryonGet(decodeURIComponent(tryonMatch[1]));

    const resultMatch = path.match(/^\/api\/results\/([^/]+)$/);
    if (resultMatch) {
      const t = tryons.get(decodeURIComponent(resultMatch[1]));
      if (t) return jsonResponse({ ok: true, url: t.live.image });
      return jsonResponse({ ok: false, code: 'NOT_FOUND', message: 'Not found.' }, 404);
    }
    return jsonResponse({ ok: false, code: 'NOT_FOUND', message: 'Not found.' }, 404);
  }

  window.fetch = async function (input, init) {
    let url = '';
    if (typeof input === 'string') url = input;
    else if (input && typeof input.url === 'string') url = input.url;
    else if (input && typeof input.href === 'string') url = input.href;
    let path = url;
    let query = new URLSearchParams();
    const qi = path.indexOf('?');
    if (qi >= 0) { query = new URLSearchParams(path.slice(qi + 1)); path = path.slice(0, qi); }
    if (!path.startsWith('/api/')) return realFetch(input, init);
    await loadData();
    return handleApi(path, query, init);
  };

  // The boot JSON (window.HUEFIT_BOOT) tells us which sample models exist.
  const boot = window.HUEFIT_BOOT || {};
  db.samples = boot.samples || [];
})();
