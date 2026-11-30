/* TraceSon : socle commun des modules « pro » (réglages de l'organisme, rôles, état du serveur, mode démonstration). */
(function () {
  "use strict";
  var TS = window.TSPro = window.TSPro || {}, A = null, reglages = {}, charge = false;
  var listeners = [];
  TS.ready = function (fn) { if (A) fn(A); else listeners.push(fn); };
  window.addEventListener("tsapp", function () { A = window.TSApp; listeners.splice(0).forEach(function (f) { f(A); }); init(); }, { once: true });

  TS.reglages = {
    get: function () { return reglages; },
    load: async function () { try { reglages = await A.call("/api/settings"); charge = true; } catch (e) { reglages = reglages || {}; } apply(); return reglages; },
    save: async function (patch) { reglages = await A.call("/api/settings", patch); apply(); return reglages; },
  };
  TS.fmt = {
    date: function (t) { return new Date(t).toLocaleDateString("fr-FR", { day: "2-digit", month: "short", year: "numeric" }); },
    heure: function (t) { return new Date(t).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }); },
    datetime: function (t) { return TS.fmt.date(t) + " " + TS.fmt.heure(t); },
    octets: function (n) { return n >= 1073741824 ? (n / 1073741824).toFixed(1) + " Go" : n >= 1048576 ? (n / 1048576).toFixed(1) + " Mo" : Math.max(1, Math.round(n / 1024)) + " Ko"; },
    depuis: function (t) { var s = Math.max(0, (Date.now() - t) / 1000); if (s < 60) return "à l'instant"; if (s < 3600) return "il y a " + Math.round(s / 60) + " min"; if (s < 86400) return "il y a " + Math.round(s / 3600) + " h"; return "il y a " + Math.round(s / 86400) + " j"; },
    duree: function (s) { s = Math.round(s); if (s < 60) return s + " s"; if (s < 3600) return Math.floor(s / 60) + " min"; var h = Math.floor(s / 3600); return h + " h " + String(Math.floor(s % 3600 / 60)).padStart(2, "0"); },
    n: function (x) { return Number(x || 0).toLocaleString("fr-FR"); },
  };
  TS.demo = function () { return reglages.mode_demo === true; };

  function apply() {
    if (!A) return;
    var me = A.me, role = me ? me.role : "";
    document.body.dataset.role = role;
    var admin = role === "admin";
    ["tab-admin", "navgAdmin"].forEach(function (id) { var e = A.$(id); if (e) e.hidden = !admin; });
    var org = reglages.org_nom; var r = A.$("orgRole"); if (r) r.textContent = org ? org : "Organisme de gestion";
    var demo = TS.demo();
    ["rt-sim", "rt-live"].forEach(function (id) { var e = A.$(id); if (e) e.hidden = !demo; });
    var lp = A.$("lpDemo"); if (lp) lp.hidden = !demo;
    document.body.classList.toggle("demo-off", !demo);
    if (window.TSPro.afterApply) window.TSPro.afterApply();
  }
  TS.apply = apply;

  var etatServeur = null;
  async function ping() {
    var s = A.$("srvState"); if (!s) return;
    try {
      var st = await fetch("/api/state", { credentials: "same-origin", cache: "no-store" }).then(function (r) { if (!r.ok) throw 0; return r.json(); });
      etatServeur = st; s.className = "offline ok"; s.querySelector("span").textContent = "Serveur · v" + (st.version || "");
      s.title = st.remote ? "Accès distant : fonctions sensibles désactivées" : "Serveur TraceSon local connecté";
      if (st.remote) { s.className = "offline warn"; s.querySelector("span").textContent = "Accès distant"; }
    } catch (e) { s.className = "offline ko"; s.querySelector("span").textContent = "Serveur injoignable"; s.title = "Le serveur TraceSon ne répond pas"; }
  }

  function init() {
    var last = null, loaded = false;
    setInterval(function () {
      var me = A.me; var key = me ? me.id + ":" + me.role : "";
      if (key !== last) { last = key; apply(); if (me && !loaded) { loaded = true; TS.reglages.load(); } if (!me) loaded = false; }
    }, 800);
    ping(); setInterval(ping, 30000);
    apply();
  }
  /* Verrouillage de l'affichage : pendant une surveillance, on ne déconnecte pas (elle s'arrêterait) : on masque l'écran
     jusqu'à ce que la personne redonne son mot de passe. La surveillance continue en arrière-plan. */
  TS.lockDisplay = function () {
    if (document.getElementById("proLock") || !A.me) return;
    var o = document.createElement("div"); o.id = "proLock"; o.className = "pro-lock"; o.setAttribute("role", "dialog"); o.setAttribute("aria-modal", "true");
    o.innerHTML = '<div class="pro-lock-card"><h3>Affichage verrouillé</h3><p>La surveillance continue en arrière-plan. Entrez votre mot de passe pour reprendre la main.</p><input type="password" id="proLockPw" autocomplete="current-password" aria-label="Mot de passe"><p class="msg" id="proLockMsg" role="alert"></p><button class="btn primary big" id="proLockGo" type="button">Déverrouiller</button></div>';
    document.body.appendChild(o);
    var pw = o.querySelector("#proLockPw"), go = function () {
      A.call("/api/login", { id: A.me.id, pw: pw.value }).then(function () { o.remove(); }).catch(function (e) { o.querySelector("#proLockMsg").textContent = e.message; pw.value = ""; pw.focus(); });
    };
    o.querySelector("#proLockGo").addEventListener("click", go); pw.addEventListener("keydown", function (e) { if (e.key === "Enter") go(); }); setTimeout(function () { pw.focus(); }, 50);
  };
  /* Pastille « Surveillance en cours » dans le menu : visible depuis toutes les pages. */
  TS.ready(function () {
    var foot = document.querySelector(".side-foot"); if (!foot || document.getElementById("monSide")) return;
    var b = document.createElement("button"); b.type = "button"; b.id = "monSide"; b.className = "mon-side"; b.hidden = true; b.setAttribute("data-t", "rec");
    b.innerHTML = '<i class="mon-dot on"></i><span><b>Surveillance en cours</b><small id="monSideTxt"></small></span>';
    foot.parentNode.insertBefore(b, foot);
    setInterval(function () {
      var m = TS.monitor && TS.monitor.state(), on = !!(m && m.running);
      b.hidden = !on; if (on) document.getElementById("monSideTxt").textContent = A.plural(TS.monitor.config().ids.length, "radio", "radios") + " · " + A.plural(m.found, "détection", "détections");
    }, 2000);
  });
  TS.etat = function () { return etatServeur; };
  if (window.TSApp && !A) { A = window.TSApp; listeners.splice(0).forEach(function (f) { f(A); }); init(); }
})();
