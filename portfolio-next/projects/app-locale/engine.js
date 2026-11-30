/* TraceSon : moteur d'empreinte acoustique (JavaScript, sans dépendance).
   Principe : pics du spectrogramme, paires de pics (ancre, cible), vote sur le décalage temporel.
   Entrée : signal mono Float32Array échantillonné à 11025 Hz. */
(function (root) {
  "use strict";
  var SR = 11025, N_FFT = 1024, HOP = 256, HALF = N_FFT / 2 + 1;
  var FRAME_S = HOP / SR, PEAKS_PER_SEC = 30, FAN_OUT = 5, DT_MAX = 64, DF_MAX = 64;
  var PER_SEC = Math.round(1 / FRAME_S);
  var SPEEDS = [0.94, 0.955, 0.97, 0.985, 1.0, 1.015, 1.03, 1.045, 1.06];

  var win = new Float32Array(N_FFT), cosT = new Float32Array(N_FFT / 2), sinT = new Float32Array(N_FFT / 2), rev = new Uint16Array(N_FFT);
  (function init() {
    var bits = Math.log2(N_FFT), i, j, x, b;
    for (i = 0; i < N_FFT; i++) {
      win[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / N_FFT);
      x = i; j = 0;
      for (b = 0; b < bits; b++) { j = (j << 1) | (x & 1); x >>= 1; }
      rev[i] = j;
    }
    for (i = 0; i < N_FFT / 2; i++) { cosT[i] = Math.cos(-2 * Math.PI * i / N_FFT); sinT[i] = Math.sin(-2 * Math.PI * i / N_FFT); }
  })();

  function fft(re, im) {
    var n = N_FFT, i, j, t, size, half, step, k, a, b, tr, ti;
    for (i = 0; i < n; i++) {
      j = rev[i];
      if (j > i) { t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    for (size = 2; size <= n; size <<= 1) {
      half = size >> 1; step = n / size;
      for (i = 0; i < n; i += size) {
        for (j = 0, k = 0; j < half; j++, k += step) {
          a = i + j; b = a + half;
          tr = re[b] * cosT[k] - im[b] * sinT[k];
          ti = re[b] * sinT[k] + im[b] * cosT[k];
          re[b] = re[a] - tr; im[b] = im[a] - ti;
          re[a] += tr; im[a] += ti;
        }
      }
    }
  }

  /* Empreinte : retourne {h: hash[], t: image de l'ancre[]}, triés par temps croissant. */
  function fingerprint(y) {
    var nF = Math.floor((y.length - N_FFT) / HOP) + 1;
    if (nF < 1) return { h: new Int32Array(0), t: new Int32Array(0) };
    var R = 10, CH = 1200, re = new Float32Array(N_FFT), im = new Float32Array(N_FFT), gmax = 0;
    var ct = [], cf = [], cm = [];
    var a, b, lo, hi, n, M, Fm, t, f, k, m, v, o, i, base;
    for (a = 0; a < nF; a += CH) {
      b = Math.min(nF, a + CH); lo = Math.max(0, a - R); hi = Math.min(nF, b + R); n = hi - lo;
      M = new Float32Array(n * HALF);
      for (t = lo; t < hi; t++) {
        o = t * HOP;
        for (i = 0; i < N_FFT; i++) { re[i] = y[o + i] * win[i]; im[i] = 0; }
        fft(re, im);
        base = (t - lo) * HALF;
        for (f = 0; f < HALF; f++) { m = Math.sqrt(re[f] * re[f] + im[f] * im[f]); M[base + f] = m; if (m > gmax) gmax = m; }
      }
      Fm = new Float32Array(n * HALF);
      for (t = 0; t < n; t++) {
        for (f = 0; f < HALF; f++) {
          m = 0;
          for (k = Math.max(0, f - R); k <= Math.min(HALF - 1, f + R); k++) { v = M[t * HALF + k]; if (v > m) m = v; }
          Fm[t * HALF + f] = m;
        }
      }
      for (t = a; t < b; t++) {
        for (f = 0; f < HALF; f++) {
          m = 0;
          for (k = Math.max(lo, t - R); k <= Math.min(hi - 1, t + R); k++) { v = Fm[(k - lo) * HALF + f]; if (v > m) m = v; }
          v = M[(t - lo) * HALF + f];
          if (v === m && v > 0) { ct.push(t); cf.push(f); cm.push(v); }
        }
      }
    }
    var thr = gmax * 1e-3, sel = [], s = 0, e, blk, idx, c;
    while (s < ct.length) {
      blk = Math.floor(ct[s] / PER_SEC); e = s; idx = [];
      while (e < ct.length && Math.floor(ct[e] / PER_SEC) === blk) { if (cm[e] > thr) idx.push(e); e++; }
      idx.sort(function (p, q) { return cm[q] - cm[p]; });
      for (c = 0; c < Math.min(PEAKS_PER_SEC, idx.length); c++) sel.push(idx[c]);
      s = e;
    }
    sel.sort(function (p, q) { return ct[p] - ct[q] || cf[p] - cf[q]; });
    var H = [], T = [], N = sel.length, i2, j2, dt, cnt;
    for (i2 = 0; i2 < N; i2++) {
      cnt = 0;
      for (j2 = i2 + 1; j2 < N; j2++) {
        dt = ct[sel[j2]] - ct[sel[i2]];
        if (dt >= DT_MAX) break;
        if (dt < 1 || Math.abs(cf[sel[j2]] - cf[sel[i2]]) > DF_MAX) continue;
        H.push((cf[sel[i2]] << 17) | (cf[sel[j2]] << 7) | dt);
        T.push(ct[sel[i2]]);
        if (++cnt >= FAN_OUT) break;
      }
    }
    return { h: Int32Array.from(H), t: Int32Array.from(T) };
  }

  /* Lecture à la vitesse f (f > 1 : plus rapide, plus aigu), interpolation linéaire. */
  function speed(y, f) {
    if (f === 1) return y;
    var n = Math.floor((y.length - 1) / f), out = new Float32Array(n), i, x, i0, fr;
    for (i = 0; i < n; i++) { x = i * f; i0 = x | 0; fr = x - i0; out[i] = y[i0] * (1 - fr) + y[i0 + 1] * fr; }
    return out;
  }

  function Index() { this.db = new Map(); this.ids = []; this.hashes = 0; }
  Index.prototype.add = function (id, y) { return this.addFingerprint(id, fingerprint(y)); };
  /* Ajoute une empreinte déjà calculée. Un morceau est limité à 65535 images (environ 25 minutes). */
  Index.prototype.addFingerprint = function (id, fp) {
    var sid = this.ids.length, i, list, previous = -1, time;
    if (sid >= 65536) throw new Error("Catalogue trop grand (65 536 morceaux au maximum)");
    if (!fp || !fp.h || !fp.t || fp.h.length !== fp.t.length) throw new Error("Empreinte audio incorrecte");
    for (i = 0; i < fp.t.length; i++) {
      time = fp.t[i];
      if (!Number.isInteger(time) || time < previous || time > 65535) throw new Error("Empreinte audio incorrecte ou morceau trop long (25 minutes au maximum)");
      previous = time;
    }
    this.ids.push(id);
    for (i = 0; i < fp.h.length; i++) {
      list = this.db.get(fp.h[i]);
      if (!list) { list = []; this.db.set(fp.h[i], list); }
      else if (list instanceof Uint32Array) { list = Array.from(list); this.db.set(fp.h[i], list); }
      list.push(sid * 65536 + fp.t[i]);
    }
    this.hashes += fp.h.length;
    return fp.h.length;
  };
  /* Compacte les listes fréquentes sans ajouter un buffer séparé pour chaque hash rare. */
  Index.prototype.compact = function () {
    this.db.forEach(function (list, hash, db) {
      if (!(list instanceof Uint32Array) && list.length >= 32) db.set(hash, Uint32Array.from(list));
    });
    return this;
  };

  /* Vote sur une tranche [i0, i1[ d'une empreinte : retourne le meilleur score par morceau. */
  function votes(index, fp, i0, i1) {
    var v = new Map(), best = new Array(index.ids.length).fill(0), i, list, j, e, sid, key, c;
    for (i = i0; i < i1; i++) {
      list = index.db.get(fp.h[i]);
      if (!list) continue;
      for (j = 0; j < list.length; j++) {
        e = list[j]; sid = Math.floor(e / 65536);
        key = sid * 100000 + (((e & 65535) - fp.t[i]) >> 1) + 50000;
        c = (v.get(key) || 0) + 1; v.set(key, c);
        if (c > best[sid]) best[sid] = c;
      }
    }
    return best;
  }

  function lowerBound(t, x) { var lo = 0, hi = t.length, mid; while (lo < hi) { mid = (lo + hi) >> 1; if (t[mid] < x) lo = mid + 1; else hi = mid; } return lo; }
  function tick() { return new Promise(function (r) { setTimeout(r, 0); }); }

  /* Extrait court : meilleurs morceaux (jusqu'à k) dont le score atteint T, vitesse tolérée. */
  async function identify(index, y, opt) {
    opt = opt || {};
    var speeds = opt.speeds || SPEEDS, T = opt.T || 8, k = opt.k || 2, best = new Array(index.ids.length).fill(0), r, fp, sc, i;
    for (r = 0; r < speeds.length; r++) {
      fp = fingerprint(speed(y, speeds[r]));
      sc = votes(index, fp, 0, fp.h.length);
      for (i = 0; i < sc.length; i++) if (sc[i] > best[i]) best[i] = sc[i];
      if (opt.onProgress) opt.onProgress((r + 1) / speeds.length);
      await tick();
    }
    var out = [];
    for (i = 0; i < best.length; i++) if (best[i] >= T) out.push({ id: index.ids[i], score: best[i] });
    out.sort(function (p, q) { return q.score - p.score; });
    return out.slice(0, k);
  }

  /* Enregistrement long : fenêtres de W secondes tous les H secondes, regroupées en diffusions. */
  async function detect(index, y, opt) {
    opt = opt || {};
    var speeds = opt.speeds || SPEEDS, T = opt.T || 8, W = opt.W || 8, H = opt.H || 2, dur = y.length / SR;
    var fps = [], r, s, w, wins = [], best, bi, i0, i1, sc, i, fp, rate;
    for (r = 0; r < speeds.length; r++) {
      fps.push(fingerprint(speed(y, speeds[r])));
      if (opt.onProgress) opt.onProgress((r + 1) / speeds.length * 0.8);
      await tick();
    }
    for (s = 0; s + W <= dur; s += H) {
      best = 0; bi = -1;
      for (r = 0; r < speeds.length; r++) {
        fp = fps[r]; rate = speeds[r];
        i0 = lowerBound(fp.t, Math.floor(s / rate / FRAME_S));
        i1 = lowerBound(fp.t, Math.floor((s + W) / rate / FRAME_S));
        sc = votes(index, fp, i0, i1);
        for (i = 0; i < sc.length; i++) if (sc[i] > best) { best = sc[i]; bi = i; }
      }
      wins.push({ s: s, id: bi >= 0 ? index.ids[bi] : null, score: best });
      if (opt.onProgress && wins.length % 40 === 0) { opt.onProgress(0.8 + 0.2 * Math.min(1, s / dur)); await tick(); }
    }
    /* Deux seuils : une diffusion démarre à T, puis elle est prolongée par les fenêtres voisines
       du même morceau dont le score atteint TLOW. Un trou de GAP fenêtres au plus entre deux
       détections du même morceau est comblé. */
    var TLOW = opt.TLOW || 5, GAP = opt.GAP || 5, mark = wins.map(function (x) { return x.score >= T ? x.id : null; }), n = wins.length, j, ch;
    do {
      ch = false;
      for (j = 0; j < n; j++) if (mark[j] === null && wins[j].id !== null && wins[j].score >= TLOW && ((j > 0 && mark[j - 1] === wins[j].id) || (j < n - 1 && mark[j + 1] === wins[j].id))) { mark[j] = wins[j].id; ch = true; }
    } while (ch);
    for (j = 0; j < n; j++) {
      if (mark[j] !== null) continue;
      var k2 = j; while (k2 < n && mark[k2] === null) k2++;
      if (j > 0 && k2 < n && mark[j - 1] === mark[k2] && k2 - j <= GAP) { for (var q = j; q < k2; q++) mark[q] = mark[k2]; }
      j = k2;
    }
    var events = [], cur = null;
    for (j = 0; j < n; j++) {
      if (mark[j] === null) { cur = null; continue; }
      if (cur && cur.id === mark[j]) { cur.end = wins[j].s + W; cur.scores.push(wins[j].score); }
      else { cur = { id: mark[j], start: wins[j].s, end: wins[j].s + W, scores: [wins[j].score] }; events.push(cur); }
    }
    events.forEach(function (e) {
      var a2 = e.scores.slice().sort(function (p, q) { return p - q; });
      e.confidence = a2[a2.length >> 1];
      delete e.scores;
    });
    return { events: events, windows: wins };
  }

  var api = { SR: SR, SPEEDS: SPEEDS, FRAME_S: FRAME_S, fingerprint: fingerprint, speed: speed, Index: Index, identify: identify, detect: detect };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TraceSon = api;
})(typeof self !== "undefined" ? self : this);
