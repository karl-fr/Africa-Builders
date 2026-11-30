/* TraceSon : surveillance continue des radios en ligne.
   Un « poste de surveillance » écoute en rotation les radios choisies (jusqu'à plusieurs centaines) :
   - le serveur relaie chaque flux (une tranche de quelques secondes à la fois) ;
   - le navigateur décode la tranche, et des « workers » la comparent à l'index du catalogue ;
   - chaque détection est ajoutée à la traçabilité, avec la station, la date et l'heure.
   Ce n'est pas une écoute 24 h sur 24 de chaque radio : c'est un échantillonnage tournant. La fréquence de passage
   dépend du nombre de radios et du nombre de captures simultanées (voir l'estimation affichée). */
(function () {
  "use strict";
  var TS = window.TSPro = window.TSPro || {}, A = null, root = null, built = false;
  var KEY = "traceson-poste";
  var cfg = chargerCfg();
  var S = { lastSync: 0, syncing: false, sv: null, hist: {}, faibles: [], want: false, running: false, st: {}, passes: 0, found: 0, errs: 0, since: 0, feed: [], filtre: "tous", q: "", pays: "", limite: 100, actifs: [], tickMs: 0 };
  var pool = { workers: [], ver: "", jobs: {}, n: 0, prets: 0, charge: [] };
  var hb = null;

  function chargerCfg() {
    var d = { id: "poste-" + Math.random().toString(36).slice(2, 8), nom: "Poste de surveillance", sec: 20, parallel: 16, gap: 120, seuil: 0, auto: false, ids: [] };
    try { var j = JSON.parse(localStorage.getItem(KEY) || "{}"); for (var k in j) d[k] = j[k]; } catch (e) {}
    return d;
  }
  function sauver() { try { localStorage.setItem(KEY, JSON.stringify(cfg)); } catch (e) {} }

  TS.ready(function (a) { A = a; });
  /* Seuil de reconnaissance. Une fausse alerte devient plus probable quand le catalogue grandit (plus d'empreintes à croiser par hasard).
   Mesure : avec 9 œuvres (168 000 empreintes), sur 4 600 fenêtres de 8 s de vraies radios, le meilleur score d'un faux candidat est resté à 6 ou moins,
   et diminue d'un facteur 0,3 environ à chaque point. Le seuil automatique garde la probabilité de fausse alerte par fenêtre sous 1 sur 1 million,
   en extrapolant à la taille du catalogue. C'est une estimation : elle est à confirmer sur de vraies diffusions. */
  function seuilAuto() {
    var h = 0; A.songs.forEach(function (s) { h += (s.fp && s.fp.h ? s.fp.h.length : 0); });
    var f = Math.max(1, h / 168000);
    return Math.max(10, Math.min(40, Math.ceil(8 + Math.log(f * 0.0004 / 1e-6) / Math.log(1 / 0.3))));
  }
  function seuil() { return cfg.seuil > 0 ? cfg.seuil : seuilAuto(); }
  TS.monitor = { seuil: seuil, show: show, start: start, stop: stop, config: function () { return cfg; }, state: function () { return S; } };

  /* ------------------------------------------------------------ pool de workers */
  function signature() { return A.songs.map(function (s) { return s.id + ":" + (s.fp && s.fp.h ? s.fp.h.length : 0); }).join("|"); }
  function creerPool() {
    if (pool.workers.length) return;
    var n = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 4) - 1));
    for (var i = 0; i < n; i++) {
      var w = new Worker("pro/monitor-worker.js");
      w.onmessage = function (ev) {
        var d = ev.data;
        if (d.t === "ready") { pool.prets++; }
        else if (d.t === "result") { var j = pool.jobs[d.job]; if (j) { delete pool.jobs[d.job]; pool.charge[j.w]--; d.error ? j.rej(new Error(d.error)) : j.res({ events: d.events, scores: d.scores || [] }); } }
        else if (d.t === "tick") { planifier(); }
      };
      w.onerror = function () {};
      pool.workers.push(w); pool.charge.push(0);
    }
    pool.workers[0].postMessage({ t: "tick", ms: 700 });
  }
  function envoyerIndex() {
    var ver = signature(); if (ver === pool.ver && pool.prets >= pool.workers.length) return;
    pool.ver = ver; pool.prets = 0;
    var songs = A.songs.filter(function (s) { return s.fp && s.fp.h && s.fp.h.length; }).map(function (s) { return { id: s.id, h: Int32Array.from(s.fp.h), t: Int32Array.from(s.fp.t) }; });
    pool.workers.forEach(function (w) { w.postMessage({ t: "index", ver: ver, songs: songs }); });
  }
  function detecter(pcm) {
    return new Promise(function (res, rej) {
      var w = 0; for (var i = 1; i < pool.workers.length; i++) if (pool.charge[i] < pool.charge[w]) w = i;
      var job = ++pool.n; pool.jobs[job] = { res: res, rej: rej, w: w }; pool.charge[w]++;
      pool.workers[w].postMessage({ t: "detect", job: job, pcm: pcm }, [pcm.buffer]);
    });
  }

  /* ------------------------------------------------------------ ordonnanceur */
  function stations() { return (A.radios() || []).filter(function (r) { return cfg.ids.indexOf(r.id) >= 0; }); }
  function st(r) { return S.st[r.id] || (S.st[r.id] = { r: r, etat: "attente", next: 0, n: 0, found: 0, bad: 0, streak: 0, last: 0, res: "", busy: false }); }
  function actives() { var c = 0; for (var k in S.st) if (S.st[k].busy) c++; return c; }
  var LOT = 16;   // radios par requête (le navigateur n'ouvre que 6 connexions à la fois vers le serveur)

  function planifier() {
    if (!S.running) return;
    var now = Date.now();
    if (now - S.lastSync > 60000 && !S.syncing) { S.lastSync = now; synchroniser(); }
    var libre = cfg.parallel - actives();
    if (libre <= 0) return;
    var cands = [], liste = A.radios() || [];
    cfg.ids.forEach(function (id) {
      var r = liste.filter(function (x) { return x.id === id; })[0]; if (!r) return;
      var s = st(r); if (s.busy || s.etat === "hls" || s.next > now) return; cands.push(s);
    });
    cands.sort(function (a, b) { return a.next - b.next; });
    while (libre > 0 && cands.length) { var n = Math.min(LOT, libre, cands.length); libre -= n; lot(cands.splice(0, n)); }
    maj();
  }

  /* Le catalogue est partagé : quand un autre agent ajoute une œuvre, le poste la prend en compte sans rechargement. */
  async function synchroniser() {
    S.syncing = true;
    try {
      var v = await A.call("/api/data/songs-version"), cle = v.n + ":" + v.v;
      if (S.sv === null) S.sv = cle;
      else if (cle !== S.sv) { await A.reloadData(); S.sv = cle; envoyerIndex(); }
    } catch (e) {} finally { S.syncing = false; }
  }

  function echec(s, msg, definitif) {
    s.bad++; S.errs++; s.streak++; s.last = Date.now(); s.etat = definitif ? "hls" : (s.streak >= 8 ? "hors" : "erreur");
    s.res = A.hhmmss(new Date()) + " : " + msg;
    s.next = Date.now() + (definitif ? 24 * 3600 : Math.min(s.streak >= 8 ? 30 * 60 : 15 * 60, 30 * Math.pow(2, Math.min(s.streak, 6)))) * 1000;
    s.busy = false;
  }

  /* Un lot : une seule requête pour plusieurs radios, puis chaque tranche est décodée et analysée séparément. */
  async function lot(batch) {
    var sec = cfg.sec, debut = new Date(), ctl = new AbortController(), kill = setTimeout(function () { ctl.abort(); }, (sec + 70) * 1000);
    batch.forEach(function (s) { s.busy = true; s.etat = "capture"; });
    var recs = [];
    try {
      var res = await fetch("/api/radio/lot?sec=" + sec + "&ids=" + batch.map(function (s) { return encodeURIComponent(s.r.id); }).join(","), { credentials: "same-origin", signal: ctl.signal });
      if (res.status === 401) { clearTimeout(kill); batch.forEach(function (s) { s.busy = false; s.etat = "attente"; }); stop(true); notice("La session a expiré : reconnectez-vous. La surveillance reprendra toute seule."); return; }
      if (!res.ok) throw new Error("serveur : " + res.status);
      var buf = new Uint8Array(await res.arrayBuffer()), dv = new DataView(buf.buffer), o = 0;
      while (o + 7 <= buf.length) { var idx = dv.getUint16(o), stt = dv.getUint8(o + 2), len = dv.getUint32(o + 3); o += 7; recs.push({ i: idx, st: stt, d: buf.slice(o, o + len) }); o += len; }
    } catch (e) {
      clearTimeout(kill); batch.forEach(function (s) { echec(s, e.name === "AbortError" ? "délai dépassé" : e.message || "échec"); }); maj(); return;
    }
    clearTimeout(kill);
    var vus = {};
    recs.forEach(function (rc) { var s = batch[rc.i]; if (!s) return; vus[rc.i] = 1; traiter(s, rc.st, rc.d, debut); });
    batch.forEach(function (s, i) { if (!vus[i]) { echec(s, "pas de réponse"); } });
    maj();
  }

  async function traiter(s, statut, data, debut) {
    var r = s.r;
    if (!S.running) { s.busy = false; s.etat = "arrêtée"; return; }
    if (statut !== 0) { echec(s, { 1: "radio inconnue", 2: "serveur occupé", 3: "HLS : non pris en charge en continu", 4: "radio muette" }[statut] || "échec", statut === 3); maj(); return; }
    try {
      s.etat = "analyse";
      var pcm = await A.decode(data.buffer), dur = pcm.length / A.SR, events = [];
      if (dur >= 9) {
        var rep = await detecter(pcm); events = rep.events;
        rep.scores.forEach(function (sc) { var k = Math.min(40, sc); S.hist[k] = (S.hist[k] || 0) + 1; });
        // seuil de reconnaissance : une détection faible est écartée (mais gardée à part, pour être relue)
        var T = seuil(), faibles = events.filter(function (e) { return e.confidence < T; });
        faibles.forEach(function (e) { S.faibles.unshift({ t: debut, station: r.nom, id: e.id, conf: e.confidence, dur: Math.round(e.end - e.start) }); });
        S.faibles = S.faibles.slice(0, 30);
        events = events.filter(function (e) { return e.confidence >= T; });
      }
      s.n++; s.streak = 0; s.last = Date.now(); s.etat = "ok"; S.passes++;
      if (events.length) {
        s.found += events.length; S.found += events.length;
        s.res = A.hhmmss(debut) + " : " + A.titleOf(events[events.length - 1].id);
        enregistrer(r, debut, dur, events);
      } else s.res = A.hhmmss(debut) + " : rien du catalogue";
      s.next = Date.now() + cfg.gap * 1000; s.busy = false;
    } catch (e) { echec(s, "son illisible"); }
    maj();
  }

  function enregistrer(r, debut, dur, events) {
    events.forEach(function (e) { e.rid = A.uid(); e.review = "auto"; });
    var ses = A.logParts([{ source: r.nom + " (en ligne, " + A.hhmmss(debut) + ")", station: r.nom, dur: dur, events: events }])[0];
    if (ses) { ses.station = r.nom; ses.bdate = debut.getFullYear() + "-" + String(debut.getMonth() + 1).padStart(2, "0") + "-" + String(debut.getDate()).padStart(2, "0"); A.saveSession(ses); }
    events.forEach(function (e) { S.feed.unshift({ t: new Date(debut.getTime() + e.start * 1000), station: r.nom, pays: r.pays, id: e.id, dur: Math.round(e.end - e.start), conf: e.confidence }); });
    S.feed = S.feed.slice(0, 40);
  }

  function start() {
    if (S.running) return;
    if (!A.songs.length) { notice("Le catalogue est vide : TraceSon n'a rien à reconnaître. Ajoutez des œuvres d'abord."); return; }
    if (!cfg.ids.length) { notice("Choisissez au moins une radio."); return; }
    A.rebuild(); creerPool(); envoyerIndex();
    S.running = true; S.want = true; S.since = Date.now(); S.passes = S.found = S.errs = 0; S.st = {}; S.hist = {}; S.faibles = [];
    stations().forEach(function (r) { var s = st(r); if (A.isHls(r)) { s.etat = "hls"; s.res = "HLS : non pris en charge en continu"; } });
    if (!hb) { hb = setInterval(battement, 60000); } battement(); maj(); planifier();
    window.addEventListener("beforeunload", garde);
  }
  function stop(auto) { if (auto !== true) S.want = false; S.running = false; Object.keys(S.st).forEach(function (k) { if (!S.st[k].busy) S.st[k].etat = "arrêtée"; }); battement(); maj(); window.removeEventListener("beforeunload", garde); }
  function garde(e) { if (S.running) { e.preventDefault(); e.returnValue = ""; } }
  function battement() {
    if (!A || !A.me || A.me.role === "lecteur") return;
    var etat = { stations: cfg.ids.length, seuil: seuil(), actif: S.running, passes: S.passes, detections: S.found, erreurs: S.errs, depuis: S.since, parallele: cfg.parallel, tranche: cfg.sec };
    A.call("/api/monitor", { id: cfg.id, nom: cfg.nom, etat: etat }).catch(function () {});
  }
  function notice(t) { var m = A.$("monMsg"); if (m) { m.textContent = t; m.hidden = false; } }

  /* ------------------------------------------------------------ interface */
  function show() {
    root = A && A.$("proMonitor"); if (!root) return;
    if (!built) { build(); built = true; }
    A.loadRadios().then(function () { remplirPays(); liste(); maj(); }).catch(function () { notice("La liste des radios n'a pas pu être chargée."); });
    A.call("/api/monitor").then(function (l) { S.actifs = l; maj(); }).catch(function () {});
    if (A.me && A.me.role === "lecteur") root.classList.add("lecture");
  }

  function build() {
    root.innerHTML = '' +
      '<div class="mon-head card"><div class="mon-st"><span class="mon-pill" id="monPill">Arrêtée</span><div><h3>Surveillance continue des radios</h3><p id="monSub"></p></div></div>' +
      '<div class="mon-act"><button class="btn primary big" id="monGo" type="button">Démarrer la surveillance</button><button class="btn" id="monLock" type="button" hidden>Verrouiller l\'affichage</button><button class="btn" id="monStop" type="button" hidden>Arrêter</button></div></div>' +
      '<p class="note" id="monMsg" hidden></p>' +
      '<div class="tiles mon-tiles" id="monTiles"></div>' +
      '<div class="mon-grid"><div class="card mon-set"><h4>Réglages du poste</h4>' +
      '<label class="fld">Nom du poste<input id="monNom" type="text" maxlength="40"></label>' +
      '<div class="mon-row"><label class="fld">Durée d\'une écoute<select id="monSec"><option value="10">10 secondes</option><option value="20">20 secondes</option><option value="30">30 secondes</option><option value="40">40 secondes</option></select></label>' +
      '<label class="fld">Radios en même temps<select id="monPar"></select></label>' +
      '<label class="fld">Pause entre deux passages<select id="monGap"><option value="30">30 secondes</option><option value="60">1 minute</option><option value="120">2 minutes</option><option value="300">5 minutes</option><option value="600">10 minutes</option></select></label></div>' +
      '<label class="fld">Exigence de reconnaissance<select id="monSeuil"><option value="0">Automatique (recommandé)</option><option value="8">Sensible : plus de fausses alertes</option><option value="12">Standard</option><option value="16">Strict : moins de fausses alertes</option><option value="24">Très strict</option></select><small class="mut" id="monSeuilInfo"></small></label>' +
      '<label class="chk"><input type="checkbox" id="monAuto"> Reprendre automatiquement quand ce poste s\'ouvre</label>' +
      '<button class="btn small" id="monLoadOrg" type="button">Charger la liste de l\'organisme</button>' +
      '<p class="mon-est" id="monEst"></p>' +
      '<p class="mut" style="font-size:12.5px;margin:6px 0 0">Gardez cette fenêtre ouverte et au premier plan sur le poste de surveillance : un navigateur ralentit les onglets cachés.</p></div>' +
      '<div class="card mon-posts"><h4>Postes de surveillance</h4><div id="monPosts" class="mon-posts-list"></div></div></div>' +
      '<div class="card mon-pick"><div class="mon-pick-h"><h4>Radios à surveiller <span class="mut" id="monCount"></span></h4>' +
      '<div class="mon-tools"><select id="monPays" aria-label="Pays"></select><input id="monQ" type="search" placeholder="Chercher une radio" aria-label="Chercher une radio">' +
      '<button class="btn small" id="monAll" type="button">Tout choisir (liste affichée)</button><button class="btn small" id="monNone" type="button">Tout retirer</button></div></div>' +
      '<div class="mon-list" id="monList"></div><button class="btn small" id="monMore" type="button" hidden>Afficher plus</button>' +
      '<details class="mon-add" id="monAddBox" hidden><summary>Ajouter une radio qui n\'est pas dans la liste</summary><div class="adm-form"><label class="fld">Nom<input id="maNom" type="text" maxlength="120"></label><label class="fld">Pays (code à deux lettres)<input id="maPays" type="text" maxlength="2" placeholder="BJ"></label><label class="fld">Adresse du flux (http ou https)<input id="maFlux" type="text" placeholder="https://..."></label><label class="fld">Site (facultatif)<input id="maSite" type="text"></label><button class="btn primary" id="maGo" type="button">Ajouter la radio</button></div><p class="msg" id="maMsg" role="status"></p></details></div>' +
      '<div class="card mon-live"><div class="mon-pick-h"><h4>État des radios suivies</h4><div class="mon-tools"><select id="monFiltre" aria-label="Filtrer"><option value="tous">Toutes</option><option value="detect">Avec détections</option><option value="probleme">En difficulté</option></select></div></div>' +
      '<div class="mon-tablewrap"><table class="mon-table"><thead><tr><th>Radio</th><th>État</th><th>Passages</th><th>Détections</th><th>Dernier résultat</th></tr></thead><tbody id="monRows"></tbody></table></div></div>' +
      '<div class="card"><h4>Dernières détections</h4><div id="monFeed" class="mon-feed"></div></div>' +
      '<details class="card mon-weak"><summary>Détections faibles écartées <span class="mut" id="monWeakN"></span></summary><p class="mut">Ces passages ont une confiance inférieure au seuil choisi : TraceSon les juge trop incertains pour les enregistrer. Ils sont gardés ici, jusqu\'à l\'arrêt de la surveillance, pour être relus.</p><div id="monWeak" class="mon-feed"></div></details>';
    var par = A.$("monPar"); [4, 8, 16, 24, 32, 48, 64].forEach(function (n) { var o = document.createElement("option"); o.value = n; o.textContent = n + (n > 1 ? " radios" : " radio"); par.appendChild(o); });
    if ([4, 8, 16, 24, 32, 48, 64].indexOf(cfg.parallel) < 0) cfg.parallel = 16; A.$("monNom").value = cfg.nom; A.$("monSec").value = String(cfg.sec); par.value = String(cfg.parallel); A.$("monGap").value = String(cfg.gap); A.$("monAuto").checked = !!cfg.auto; A.$("monSeuil").value = String([0, 8, 12, 16, 24].indexOf(cfg.seuil) >= 0 ? cfg.seuil : 0);
    A.$("monNom").addEventListener("change", function () { cfg.nom = this.value.trim() || "Poste de surveillance"; sauver(); });
    A.$("monSec").addEventListener("change", function () { cfg.sec = +this.value; sauver(); maj(); });
    par.addEventListener("change", function () { cfg.parallel = +this.value; sauver(); maj(); });
    A.$("monGap").addEventListener("change", function () { cfg.gap = +this.value; sauver(); maj(); });
    A.$("monAuto").addEventListener("change", function () { cfg.auto = this.checked; sauver(); }); A.$("monSeuil").addEventListener("change", function () { cfg.seuil = +this.value; sauver(); maj(); });
    A.$("monAddBox").hidden = !A.isAdmin();
    A.$("maGo").addEventListener("click", async function () {
      var m = A.$("maMsg");
      try { var r = await A.call("/api/radios/add", { nom: A.$("maNom").value, pays: A.$("maPays").value, flux: A.$("maFlux").value, site: A.$("maSite").value }); await A.reloadRadios(); cfg.ids.push(r.id); sauver(); remplirPays(true); liste(); maj(); m.textContent = "Radio ajoutée et choisie."; A.$("maNom").value = A.$("maFlux").value = A.$("maSite").value = ""; } catch (e) { m.textContent = e.message; }
    });
    A.$("monLoadOrg").addEventListener("click", function () { var o = TS.reglages.get().surveillance; if (!o || !o.ids || !o.ids.length) { notice("Aucune liste n'a été enregistrée par l'administrateur pour l'organisme."); return; } cfg.ids = o.ids.slice(); cfg.sec = o.sec || cfg.sec; cfg.parallel = o.parallel || cfg.parallel; cfg.gap = o.gap || cfg.gap; sauver(); A.$("monSec").value = String(cfg.sec); A.$("monPar").value = String(cfg.parallel); A.$("monGap").value = String(cfg.gap); liste(); maj(); notice("Liste de l'organisme chargée : " + cfg.ids.length + " radios."); });
    A.$("monGo").addEventListener("click", start); A.$("monStop").addEventListener("click", function () { stop(); }); A.$("monLock").addEventListener("click", function () { TS.lockDisplay(); });
    A.$("monPays").addEventListener("change", function () { S.pays = this.value; S.limite = 100; liste(); });
    A.$("monQ").addEventListener("input", function () { S.q = this.value.trim().toLowerCase(); S.limite = 100; liste(); });
    A.$("monMore").addEventListener("click", function () { S.limite += 100; liste(); });
    A.$("monFiltre").addEventListener("change", function () { S.filtre = this.value; maj(); });
    A.$("monAll").addEventListener("click", function () { affichees().forEach(function (r) { if (!A.isHls(r) && cfg.ids.indexOf(r.id) < 0) cfg.ids.push(r.id); }); sauver(); liste(); maj(); });
    A.$("monNone").addEventListener("click", function () { cfg.ids = []; sauver(); liste(); maj(); });
  }

  function remplirPays(force) {
    var sel = A.$("monPays"); if (sel.options.length && !force) return; sel.innerHTML = "";
    var noms = { DZ: "Algérie", AO: "Angola", BJ: "Bénin", BW: "Botswana", BF: "Burkina Faso", BI: "Burundi", CV: "Cap-Vert", CM: "Cameroun", CF: "Centrafrique", TD: "Tchad", KM: "Comores", CG: "Congo", CD: "RD Congo", CI: "Côte d'Ivoire", DJ: "Djibouti", EG: "Égypte", GQ: "Guinée équatoriale", ER: "Érythrée", SZ: "Eswatini", ET: "Éthiopie", GA: "Gabon", GM: "Gambie", GH: "Ghana", GN: "Guinée", GW: "Guinée-Bissau", KE: "Kenya", LS: "Lesotho", LR: "Libéria", LY: "Libye", MG: "Madagascar", MW: "Malawi", ML: "Mali", MR: "Mauritanie", MU: "Maurice", MA: "Maroc", MZ: "Mozambique", NA: "Namibie", NE: "Niger", NG: "Nigeria", RW: "Rwanda", ST: "Sao Tomé", SN: "Sénégal", SC: "Seychelles", SL: "Sierra Leone", SO: "Somalie", ZA: "Afrique du Sud", SS: "Soudan du Sud", SD: "Soudan", TZ: "Tanzanie", TG: "Togo", TN: "Tunisie", UG: "Ouganda", ZM: "Zambie", ZW: "Zimbabwe", RE: "La Réunion", YT: "Mayotte", EH: "Sahara occidental" };
    TS.paysNom = function (c) { return noms[c] || c; };
    var c = {}; (A.radios() || []).forEach(function (r) { c[r.pays] = (c[r.pays] || 0) + 1; });
    var o = document.createElement("option"); o.value = ""; o.textContent = "Tous les pays (" + (A.radios() || []).length + ")"; sel.appendChild(o);
    Object.keys(c).sort(function (a, b) { return noms[a] && noms[b] ? noms[a].localeCompare(noms[b], "fr") : a.localeCompare(b); }).forEach(function (k) { var x = document.createElement("option"); x.value = k; x.textContent = (noms[k] || k) + " (" + c[k] + ")"; sel.appendChild(x); });
  }
  function affichees() { return (A.radios() || []).filter(function (r) { return (!S.pays || r.pays === S.pays) && (!S.q || r.nom.toLowerCase().indexOf(S.q) >= 0); }); }
  function liste() {
    var box = A.$("monList"); if (!box) return; box.innerHTML = "";
    var tout = affichees(), vis = tout.slice(0, S.limite);
    vis.forEach(function (r) {
      var hls = A.isHls(r), on = cfg.ids.indexOf(r.id) >= 0, row = A.el("label", "mon-item" + (on ? " on" : "") + (hls ? " off" : ""));
      var ok = r.check_ok === true ? '<span class="tag ok">Flux OK</span>' : r.check_ok === false ? '<span class="tag none">Muet</span>' : "";
      row.innerHTML = '<input type="checkbox"' + (on ? " checked" : "") + (hls ? " disabled" : "") + '><span class="mi-n"><b></b><span class="mut"></span></span><span class="mi-t">' + ok + (hls ? '<span class="tag off">HLS</span>' : "") + "</span>";
      row.querySelector("b").textContent = r.nom; row.querySelector(".mut").textContent = (TS.paysNom ? TS.paysNom(r.pays) : r.pays) + (r.codec ? " · " + r.codec : "") + (r.debit ? " " + r.debit + " kb/s" : "");
      row.querySelector("input").addEventListener("change", function (e) {
        var i = cfg.ids.indexOf(r.id);
        if (e.target.checked && i < 0) cfg.ids.push(r.id); else if (!e.target.checked && i >= 0) cfg.ids.splice(i, 1);
        row.classList.toggle("on", e.target.checked); sauver(); maj();
      });
      box.appendChild(row);
    });
    A.$("monMore").hidden = tout.length <= S.limite;
    A.$("monCount").textContent = "· " + cfg.ids.length + " choisie" + (cfg.ids.length > 1 ? "s" : "") + " sur " + (A.radios() || []).length;
  }

  function maj() {
    if (!built || !root || !A) return;
    var run = S.running, now = Date.now(), n = cfg.ids.length;
    A.$("monPill").textContent = run ? "En cours" : "Arrêtée"; A.$("monPill").className = "mon-pill" + (run ? " on" : "");
    A.$("monGo").hidden = run; A.$("monStop").hidden = !run; A.$("monLock").hidden = !run;
    A.$("monGo").disabled = !n;
    A.$("monSub").textContent = run ? "Depuis " + TS.fmt.duree((now - S.since) / 1000) + " · " + n + " radio" + (n > 1 ? "s" : "") + " suivie" + (n > 1 ? "s" : "") : (n ? n + " radio" + (n > 1 ? "s" : "") + " choisie" + (n > 1 ? "s" : "") : "Choisissez les radios à surveiller ci-dessous");
    A.$("monSeuilInfo").textContent = "Seuil actuel : " + seuil() + " (catalogue de " + A.plural(A.songs.length, "œuvre", "œuvres") + ")";
    var tour = n ? Math.ceil(n / cfg.parallel) * (cfg.sec + 8) : 0;
    var passage = Math.max(tour, cfg.gap);
    A.$("monEst").textContent = n ? "Avec ces réglages, chaque radio est écoutée " + cfg.sec + " secondes environ toutes les " + TS.fmt.duree(passage) + (passage > 1800 ? ". C'est peu fréquent : augmentez le nombre de radios en même temps, ou réduisez la liste." : ".") : "";
    var postes = A.$("monPosts"); postes.innerHTML = "";
    if (!S.actifs.length) postes.innerHTML = '<p class="mut">Aucun poste n\'a signalé son activité ces dernières 24 heures.</p>';
    S.actifs.forEach(function (p) { var d = A.el("div", "mon-post"); d.innerHTML = '<span class="mon-dot ' + (p.actif ? "on" : "") + '"></span><div><b></b><span class="mut"></span></div>'; d.querySelector("b").textContent = p.nom; d.querySelector(".mut").textContent = (p.actif && p.etat.actif ? "En cours · " + A.plural(p.etat.stations || 0, "radio", "radios") + " · " + A.plural(p.etat.detections || 0, "détection", "détections") : "Dernier signe " + TS.fmt.depuis(p.maj)); postes.appendChild(d); });
    var act = 0, probl = 0; Object.keys(S.st).forEach(function (k) { var s = S.st[k]; if (s.etat === "ok") act++; if (s.etat === "erreur" || s.etat === "hors") probl++; });
    var tile = function (v, l, c) { return '<div class="tile ' + (c || "") + '"><b>' + v + "</b><span>" + l + "</span></div>"; };
    A.$("monTiles").innerHTML = tile(n, "radios suivies") + tile(TS.fmt.n(S.passes), "écoutes réussies") + tile(TS.fmt.n(S.found), S.found > 1 ? "détections" : "détection", S.found ? "good" : "") + tile(probl, probl > 1 ? "radios en difficulté" : "radio en difficulté", probl ? "bad" : "");
    var rows = A.$("monRows"); rows.innerHTML = "";
    var l = Object.keys(S.st).map(function (k) { return S.st[k]; });
    if (S.filtre === "detect") l = l.filter(function (s) { return s.found > 0; }); if (S.filtre === "probleme") l = l.filter(function (s) { return s.etat === "erreur" || s.etat === "hors" || s.etat === "hls"; });
    l.sort(function (a, b) { return b.found - a.found || (a.r.nom > b.r.nom ? 1 : -1); });
    l.slice(0, 150).forEach(function (s) {
      var etat = { attente: ["off", "En attente"], capture: ["mid", "Écoute"], analyse: ["mid", "Analyse"], ok: ["ok", "Suivie"], erreur: ["none", "Erreur"], hors: ["none", "Hors service"], hls: ["off", "HLS"], "arrêtée": ["off", "Arrêtée"] }[s.etat] || ["off", s.etat];
      var tr = document.createElement("tr"); tr.innerHTML = '<td><b></b><span class="mut"></span></td><td><span class="tag ' + etat[0] + '">' + etat[1] + '</span></td><td>' + s.n + '</td><td>' + s.found + '</td><td class="mut"></td>';
      tr.querySelector("b").textContent = s.r.nom; tr.querySelectorAll(".mut")[0].textContent = " " + (TS.paysNom ? TS.paysNom(s.r.pays) : s.r.pays); tr.querySelectorAll("td")[4].textContent = s.res; rows.appendChild(tr);
    });
    if (!l.length) rows.innerHTML = '<tr><td colspan="5" class="mut">' + (run ? "Aucune radio ne correspond à ce filtre." : "Démarrez la surveillance pour voir l'état de chaque radio.") + "</td></tr>";
    var feed = A.$("monFeed"); feed.innerHTML = "";
    if (!S.feed.length) feed.innerHTML = '<p class="mut">Aucune détection pour l\'instant. Une œuvre apparaît ici dès qu\'une radio la diffuse.</p>';
    var wk = A.$("monWeak"); wk.innerHTML = ""; A.$("monWeakN").textContent = S.faibles.length ? "(" + S.faibles.length + ")" : "";
    S.faibles.forEach(function (f) { var d = A.el("div", "mon-f"); d.innerHTML = '<span class="mut"></span><span><b></b></span><span class="mut"></span>'; d.children[0].textContent = A.hhmmss(f.t); d.querySelector("b").textContent = A.titleOf(f.id); d.children[2].textContent = f.station + " · confiance " + f.conf; wk.appendChild(d); });
    S.feed.slice(0, 12).forEach(function (f) { var d = A.el("div", "mon-f"); d.innerHTML = '<span class="mut"></span><span><span class="sw"></span><b></b></span><span class="mut"></span>'; d.children[0].textContent = A.hhmmss(f.t); d.querySelector(".sw").style.background = A.songColor(f.id); d.querySelector("b").textContent = A.titleOf(f.id); d.children[2].textContent = f.station + " · " + f.dur + " s"; feed.appendChild(d); });
  }
  setInterval(function () { if (S.running && built) maj(); }, 2000);

  /* reprise automatique : à l'ouverture du poste (si l'option est cochée), et après une session expirée */
  TS.ready(function () {
    if (cfg.auto) S.want = true;
    setInterval(function () {
      if (!S.want || S.running || !A.me || A.me.role === "lecteur" || !A.songs.length) return;
      A.loadRadios().then(function () { if (S.want && !S.running) start(); }).catch(function () {});
    }, 5000);
  });
})();
