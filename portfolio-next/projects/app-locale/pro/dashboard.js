/* TraceSon : tableau de bord. Chiffres réels tirés de la traçabilité : diffusions, œuvres, radios, alertes. */
(function () {
  "use strict";
  var TS = window.TSPro = window.TSPro || {}, A = null;
  TS.ready(function (a) { A = a; });
  var JOURS = 14, HEBDO = 7 * 24 * 3600 * 1000;

  function plays() {
    var out = [];
    A.sessions.forEach(function (s) { (s.events || []).forEach(function (e) { if (e.review !== "rejete") out.push({ t: s.t, station: s.station || s.source || "", e: e, id: e.id, dur: Math.max(0, (e.end || 0) - (e.start || 0)), ses: s }); }); });
    return out;
  }
  function jourCle(t) { var d = new Date(t); return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }

  TS.home = function (host) {
    if (!host || !A) return;
    var me = A.me; if (!me) return;
    var now = Date.now(), P = plays(), s7 = P.filter(function (p) { return now - p.t < HEBDO; }), s1 = P.filter(function (p) { return now - p.t < 24 * 3600 * 1000; });
    var stations7 = {}; s7.forEach(function (p) { stations7[p.station] = 1; });
    var oeuvres7 = {}; s7.forEach(function (p) { oeuvres7[p.id] = 1; });
    var h = TS.reglages.get(), hello = new Date().getHours() < 18 ? "Bonjour" : "Bonsoir";
    var lecteur = me.role === "lecteur";
    host.innerHTML = '' +
      '<div class="dash-head"><div><span class="dash-date">' + A.esc(new Date().toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" })) + (h.org_nom ? " · " + A.esc(h.org_nom) : "") + '</span><h2>' + hello + ", " + A.esc(me.nom) + '</h2><p class="mut">Voici l\'activité de vos diffusions et de votre catalogue.</p></div>' +
      '<div class="dash-actions">' + (lecteur ? "" : '<button class="btn primary" type="button" data-t="rec">Surveiller des radios</button><button class="btn" type="button" data-t="depot">Ajouter des œuvres</button>') + '<button class="btn" type="button" data-t="trace">Traçabilité</button></div></div>' +
      '<div id="dashAlerts"></div>' +
      '<div class="dash-kpis">' +
        kpi(TS.fmt.n(s1.length), s1.length > 1 ? "diffusions relevées" : "diffusion relevée", "sur les dernières 24 heures", s1.length ? "good" : "") +
        kpi(TS.fmt.n(s7.length), s7.length > 1 ? "diffusions sur 7 jours" : "diffusion sur 7 jours", A.plural(Object.keys(oeuvres7).length, "œuvre différente", "œuvres différentes")) +
        kpi(TS.fmt.n(Object.keys(stations7).length), Object.keys(stations7).length > 1 ? "radios où une œuvre a passé" : "radio où une œuvre a passé", "sur les 7 derniers jours") +
        kpi(TS.fmt.n(A.songs.length), A.songs.length > 1 ? "œuvres au catalogue" : "œuvre au catalogue", A.plural(A.artists.length, "artiste", "artistes")) +
      '</div>' +
      '<div class="dash-grid"><div class="card dash-chart"><h3>Diffusions par jour</h3><div id="dashChart"></div></div>' +
      '<div class="card"><h3>Œuvres les plus diffusées <span class="mut">7 jours</span></h3><div id="dashTopO"></div></div>' +
      '<div class="card"><h3>Radios les plus actives <span class="mut">7 jours</span></h3><div id="dashTopS"></div></div></div>' +
      '<div id="dashOnb"></div><div id="dashDemo"></div>';
    graphique(A.$("dashChart"), P, now);
    top(A.$("dashTopO"), s7, function (p) { return p.id; }, function (k) { return A.titleOf(k); }, function (k) { var s = A.songById(k); return s ? A.artistName(s) : ""; });
    top(A.$("dashTopS"), s7, function (p) { return p.station; }, function (k) { return k.replace(/ \(en ligne.*$/, "") || "Source inconnue"; }, function () { return ""; });
    alertes(A.$("dashAlerts"), P, lecteur);
    onboarding(A.$("dashOnb"), P, lecteur);
    demo(A.$("dashDemo"), lecteur);
  };

  function kpi(v, l, sub, cls) { return '<div class="kpi ' + (cls || "") + '"><b>' + v + '</b><span>' + l + '</span><small>' + (sub || "") + "</small></div>"; }

  function graphique(host, P, now) {
    var jours = [], tot = {};
    for (var i = JOURS - 1; i >= 0; i--) { var d = new Date(now - i * 86400000); jours.push({ k: jourCle(d.getTime()), d: d }); }
    P.forEach(function (p) { var k = jourCle(p.t); tot[k] = (tot[k] || 0) + 1; });
    var max = Math.max(1, Math.max.apply(null, jours.map(function (j) { return tot[j.k] || 0; })));
    var W = 640, H = 170, bw = W / JOURS, svg = '<svg viewBox="0 0 ' + W + " " + (H + 30) + '" role="img" aria-label="Diffusions par jour sur ' + JOURS + ' jours">';
    for (var g = 0; g <= 3; g++) { var y = H - g * H / 3; svg += '<line x1="0" x2="' + W + '" y1="' + y + '" y2="' + y + '" class="gl"/>'; }
    jours.forEach(function (j, i) {
      var v = tot[j.k] || 0, hh = Math.round(v / max * (H - 8)), x = i * bw + bw * 0.18;
      svg += '<rect x="' + x.toFixed(1) + '" y="' + (H - hh) + '" width="' + (bw * 0.64).toFixed(1) + '" height="' + hh + '" rx="4" class="bar' + (i === JOURS - 1 ? " today" : "") + '"><title>' + j.d.toLocaleDateString("fr-FR") + " : " + v + "</title></rect>";
      if (v) svg += '<text x="' + (x + bw * 0.32).toFixed(1) + '" y="' + (H - hh - 5) + '" class="bv">' + v + "</text>";
      if (i % 2 === 0 || i === JOURS - 1) svg += '<text x="' + (x + bw * 0.32).toFixed(1) + '" y="' + (H + 18) + '" class="bl">' + j.d.getDate() + "/" + (j.d.getMonth() + 1) + "</text>";
    });
    host.innerHTML = svg + "</svg>" + (Object.keys(tot).length ? "" : '<p class="mut dash-empty">Aucune diffusion relevée pour l\'instant. Lancez une surveillance pour les voir apparaître ici.</p>');
  }

  function top(host, list, keyf, namef, subf) {
    var m = {}; list.forEach(function (p) { var k = keyf(p); var x = m[k] || (m[k] = { k: k, n: 0, dur: 0 }); x.n++; x.dur += p.dur; });
    var arr = Object.keys(m).map(function (k) { return m[k]; }).sort(function (a, b) { return b.n - a.n || b.dur - a.dur; }).slice(0, 5), max = arr.length ? arr[0].n : 1;
    if (!arr.length) { host.innerHTML = '<p class="mut dash-empty">Rien à afficher pour le moment.</p>'; return; }
    host.innerHTML = arr.map(function (x, i) { return '<div class="toprow"><span class="rk">' + (i + 1) + '</span><div class="tn"><b>' + A.esc(namef(x.k)) + '</b><small>' + A.esc(subf(x.k)) + '</small><div class="tbar"><i style="width:' + Math.max(6, Math.round(x.n / max * 100)) + '%"></i></div></div><span class="tv">' + x.n + "</span></div>"; }).join("");
  }

  async function alertes(host, P, lecteur) {
    var items = [];
    var rp = A.reviewPairs ? A.reviewPairs().length : 0;
    if (rp) items.push({ c: "mid", t: A.plural(rp, "ressemblance à examiner", "ressemblances à examiner"), d: "Des œuvres se ressemblent dans le catalogue : doublons ou versions.", go: "cat", b: "Ouvrir le catalogue" });
    try {
      var postes = await A.call("/api/monitor"), actifs = postes.filter(function (p) { return p.actif && p.etat && p.etat.actif; });
      var local = TS.monitor && TS.monitor.state().running;
      if (!actifs.length && !local && A.songs.length && !lecteur) items.unshift({ c: "mid", t: "Aucune surveillance en cours", d: "Aucun poste n'écoute de radio en ce moment : les diffusions ne sont pas relevées.", go: "rec", b: "Lancer la surveillance" });
      else if (actifs.length) items.push({ c: "ok", t: A.plural(actifs.length, "poste de surveillance actif", "postes de surveillance actifs"), d: actifs.map(function (p) { return p.nom + " (" + A.plural(p.etat.stations || 0, "radio", "radios") + ")"; }).join(", "), go: "rec", b: "Voir" });
    } catch (e) {}
    if (A.isAdmin()) {
      try {
        var sante = await A.call("/api/health");
        if (!sante.derniere_sauvegarde || Date.now() - sante.derniere_sauvegarde > 36 * 3600 * 1000) items.push({ c: "bad", t: "Sauvegarde ancienne", d: sante.derniere_sauvegarde ? "La dernière sauvegarde date de " + TS.fmt.depuis(sante.derniere_sauvegarde) + "." : "Aucune sauvegarde n'a été trouvée.", go: "admin", b: "Sauvegardes" });
        if (sante.disque_libre < 1073741824) items.push({ c: "bad", t: "Espace disque faible", d: "Il reste " + TS.fmt.octets(sante.disque_libre) + " sur le disque du serveur.", go: "admin", b: "Voir l'état" });
      } catch (e) {}
    }
    if (!items.length) { host.innerHTML = ""; return; }
    host.innerHTML = items.map(function (i) { return '<div class="dash-alert ' + i.c + '"><div><b>' + A.esc(i.t) + "</b><span>" + A.esc(i.d) + '</span></div><button class="btn small" type="button" data-t="' + i.go + '">' + A.esc(i.b) + "</button></div>"; }).join("");
  }

  function onboarding(host, P, lecteur) {
    if (lecteur) { host.innerHTML = ""; return; }
    var cfg = TS.monitor ? TS.monitor.config() : { ids: [] };
    var steps = [
      ["Ajouter des œuvres au catalogue", "Déposez les enregistrements que TraceSon doit reconnaître.", A.songs.length > 0, "depot", "Ajouter"],
      ["Choisir les radios à surveiller", "Sélectionnez des radios d'Afrique dans la liste.", cfg.ids.length > 0, "rec", "Choisir"],
      ["Lancer la surveillance", "Le poste écoute les radios en rotation et relève les diffusions.", P.length > 0, "rec", "Démarrer"],
      ["Consulter la traçabilité", "Un tableau et un PDF par mois : œuvre, artiste, station, date, durée.", P.length > 0 && A.docs.length > 0, "trace", "Ouvrir"],
    ];
    if (steps.every(function (s) { return s[2]; })) { host.innerHTML = ""; return; }
    var fait = steps.filter(function (s) { return s[2]; }).length;
    host.innerHTML = '<div class="card dash-onb"><h3>Pour bien démarrer <span class="mut">' + fait + " sur " + steps.length + '</span></h3>' + steps.map(function (s, i) {
      return '<div class="onb ' + (s[2] ? "done" : "") + '"><span class="onb-n">' + (s[2] ? "✓" : i + 1) + '</span><div><b>' + A.esc(s[0]) + "</b><span>" + A.esc(s[1]) + "</span></div>" + (s[2] ? "" : '<button class="btn small' + (i === steps.findIndex(function (x) { return !x[2]; }) ? " primary" : "") + '" type="button" data-t="' + s[3] + '">' + A.esc(s[4]) + "</button>") + "</div>";
    }).join("") + "</div>";
  }

  function demo(host, lecteur) {
    host.innerHTML = "";
    if (lecteur || !TS.demo()) return;
    host.innerHTML = '<div class="card dash-demo"><h3>Mode démonstration</h3><p class="mut">Pour présenter l\'outil sans saisir de données. Activé par l\'administrateur (Administration, Paramètres).</p><div class="dash-actions"><button class="btn" id="proDemo" type="button">Charger les morceaux d\'exemple</button><button class="btn" id="proDemoLive" type="button">Lancer la démo en direct</button></div></div>';
    A.$("proDemo").addEventListener("click", function () { A.$("demo").click(); });
    A.$("proDemoLive").addEventListener("click", function () { A.$("demoLive").click(); });
  }
})();
