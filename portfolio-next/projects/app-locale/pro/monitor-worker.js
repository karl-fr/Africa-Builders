/* Calcul de la reconnaissance hors du fil principal : l'interface reste fluide quand plusieurs radios sont écoutées.
   Messages reçus : {t:"index", ver, songs:[{id,h,t}]}  {t:"detect", job, pcm}  {t:"tick", ms}  {t:"stop"} */
importScripts("../engine.js");
var E = self.TraceSon, idx = null, ver = "", timer = null;
self.onmessage = function (m) {
  var d = m.data;
  if (d.t === "index") {
    idx = new E.Index();
    d.songs.forEach(function (s) { try { idx.addFingerprint(s.id, { h: s.h, t: s.t }); } catch (e) {} });
    if (idx.compact) idx.compact();
    ver = d.ver; self.postMessage({ t: "ready", ver: ver });
  } else if (d.t === "detect") {
    if (!idx) { self.postMessage({ t: "result", job: d.job, error: "index absent" }); return; }
    E.detect(idx, d.pcm, { speeds: [1.0], T: 8 }).then(function (r) { self.postMessage({ t: "result", job: d.job, events: r.events, scores: (r.windows || []).map(function (w) { return w.score; }) }); }, function (e) { self.postMessage({ t: "result", job: d.job, error: String(e && e.message || e) }); });
  } else if (d.t === "tick") {
    if (timer) clearInterval(timer); timer = setInterval(function () { self.postMessage({ t: "tick" }); }, d.ms || 1000);
  } else if (d.t === "stop") { if (timer) clearInterval(timer); timer = null; }
};
