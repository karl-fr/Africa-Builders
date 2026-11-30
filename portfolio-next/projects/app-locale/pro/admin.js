/* TraceSon : administration (réservée aux administrateurs) : comptes et rôles, journal, sauvegardes, état du système, réglages. */
(function () {
  "use strict";
  var TS = window.TSPro = window.TSPro || {}, A = null, root = null, onglet = "comptes", ROLES = { admin: "Administrateur", agent: "Agent", lecteur: "Lecteur (consultation seule)" };
  var ACTIONS = { "connexion": "Connexion", "connexion.echec": "Connexion refusée", "deconnexion": "Déconnexion", "compte.premier_admin": "Premier compte créé", "compte.cree": "Compte créé", "compte.modifie": "Compte modifié", "compte.mot_de_passe": "Mot de passe changé", "donnees.clear": "Données vidées", "donnees.replace": "Données remplacées", "donnees.merge": "Données importées", "donnees.suppression": "Suppression", "sauvegarde.creee": "Sauvegarde créée", "sauvegarde.telechargee": "Sauvegarde téléchargée", "reglages.modifies": "Réglages modifiés" };
  TS.ready(function (a) { A = a; });
  TS.admin = { show: function (host) { root = host; if (!A || !A.isAdmin()) { host.innerHTML = '<div class="card empty"><h3>Accès réservé</h3><p>Cette page est réservée aux administrateurs.</p></div>'; return; } if (!host.dataset.built) { host.dataset.built = "1"; build(); } aller(onglet); } };

  function build() {
    root.innerHTML = '<div class="head"><h2>Administration</h2><p>Comptes, sécurité, sauvegardes et réglages de l\'organisme.</p></div>' +
      '<div class="rtabs" role="tablist" id="admTabs">' + [["comptes", "Comptes"], ["journal", "Journal"], ["sauvegardes", "Sauvegardes"], ["etat", "État du système"], ["reglages", "Réglages"]].map(function (t) { return '<button type="button" role="tab" data-ad="' + t[0] + '" aria-selected="false">' + t[1] + "</button>"; }).join("") + '</div><div id="admBody"></div>';
    root.querySelectorAll("[data-ad]").forEach(function (b) { b.addEventListener("click", function () { aller(b.dataset.ad); }); });
  }
  function aller(o) {
    onglet = o; root.querySelectorAll("[data-ad]").forEach(function (b) { b.setAttribute("aria-selected", b.dataset.ad === o ? "true" : "false"); });
    var body = A.$("admBody"); body.innerHTML = '<p class="mut">Chargement…</p>';
    ({ comptes: comptes, journal: journal, sauvegardes: sauvegardes, etat: etat, reglages: reglages })[o](body).catch(function (e) { body.innerHTML = '<div class="alert">' + A.esc(e.message || "Erreur") + "</div>"; });
  }
  function ligne(label, el) { var l = document.createElement("label"); l.className = "fld"; l.textContent = label; l.appendChild(el); return l; }

  async function comptes(body) {
    var st = await A.call("/api/state"), moi = A.me;
    body.innerHTML = '<div class="card"><h3>Comptes</h3><div class="adm-tablewrap"><table class="adm-table"><thead><tr><th>Nom</th><th>Rôle</th><th>Dernière connexion</th><th>État</th><th></th></tr></thead><tbody id="admUsers"></tbody></table></div></div>' +
      '<div class="card"><h3>Créer un compte</h3><p class="mut">Le mot de passe est temporaire : la personne devra en choisir un nouveau à sa première connexion.</p><div class="adm-form" id="admNew"></div><p class="msg" id="admMsg" role="status"></p></div>' +
      '<div class="card adm-roles"><h3>Ce que peut chaque rôle</h3><div class="adm-rolegrid"><div><b>Administrateur</b><span>Tout : comptes, journal, sauvegardes, réglages, coordonnées des artistes, import et suppression de données.</span></div><div><b>Agent</b><span>Ajouter et modifier des œuvres et des artistes, lancer la surveillance, consulter et exporter la traçabilité. Ne voit pas les coordonnées des artistes.</span></div><div><b>Lecteur</b><span>Consultation seule : catalogue, tableau de bord et traçabilité. Ne peut rien modifier ni lancer de surveillance.</span></div></div></div>';
    var tb = A.$("admUsers");
    st.users.forEach(function (u) {
      var tr = document.createElement("tr"), soi = u.id === moi.id;
      tr.innerHTML = '<td><b></b>' + (soi ? ' <span class="tag ok">vous</span>' : "") + '</td><td></td><td class="mut">' + (u.lastLogin ? TS.fmt.datetime(u.lastLogin) : "Jamais") + '</td><td>' + (u.disabled ? '<span class="tag none">Désactivé</span>' : u.mustChange ? '<span class="tag mid">Mot de passe à choisir</span>' : '<span class="tag ok">Actif</span>') + '</td><td class="adm-act"></td>';
      tr.querySelector("b").textContent = u.nom;
      var sel = document.createElement("select"); Object.keys(ROLES).forEach(function (r) { var o = document.createElement("option"); o.value = r; o.textContent = ROLES[r]; sel.appendChild(o); }); sel.value = u.role;
      sel.addEventListener("change", function () { agir(u.id, { role: sel.value }, "Rôle modifié."); }); tr.children[1].appendChild(sel);
      var act = tr.querySelector(".adm-act");
      if (!soi) {
        var b1 = A.el("button", "btn small", u.disabled ? "Réactiver" : "Désactiver"); b1.type = "button"; b1.addEventListener("click", function () { agir(u.id, { disabled: !u.disabled }, u.disabled ? "Compte réactivé." : "Compte désactivé."); });
        var b2 = A.el("button", "btn small", "Nouveau mot de passe"); b2.type = "button"; b2.addEventListener("click", function () { var pw = prompt("Mot de passe temporaire pour " + u.nom + " (8 caractères au moins) :"); if (pw) agir(u.id, { pw: pw }, "Mot de passe temporaire défini : " + u.nom + " devra en choisir un nouveau."); });
        act.appendChild(b1); act.appendChild(b2);
      }
      tb.appendChild(tr);
    });
    var f = A.$("admNew"), nom = A.el("input"), pw = A.el("input"), rl = A.el("select");
    nom.type = "text"; nom.placeholder = "Prénom Nom"; nom.maxLength = 40; pw.type = "text"; pw.placeholder = "Mot de passe temporaire"; pw.autocomplete = "off";
    ["agent", "lecteur", "admin"].forEach(function (r) { var o = document.createElement("option"); o.value = r; o.textContent = ROLES[r]; rl.appendChild(o); });
    var go = A.el("button", "btn primary", "Créer le compte"); go.type = "button";
    f.appendChild(ligne("Nom", nom)); f.appendChild(ligne("Mot de passe temporaire", pw)); f.appendChild(ligne("Rôle", rl)); f.appendChild(go);
    go.addEventListener("click", async function () {
      try { await A.call("/api/users", { nom: nom.value, pw: pw.value, role: rl.value }); A.$("admMsg").textContent = "Compte créé."; setTimeout(function () { aller("comptes"); }, 600); } catch (e) { A.$("admMsg").textContent = e.message; }
    });
  }
  async function agir(id, corps, ok) {
    try { await A.call("/api/users/" + id, corps); A.$("admMsg") && (A.$("admMsg").textContent = ok); setTimeout(function () { aller("comptes"); }, 400); } catch (e) { alert(e.message); aller("comptes"); }
  }

  async function journal(body) {
    var filtre = "", avant = 0, lignes = [];
    body.innerHTML = '<div class="card"><div class="mon-pick-h"><h3>Journal d\'audit</h3><div class="mon-tools"><select id="jrF"><option value="">Tout</option><option value="connexion">Connexions</option><option value="compte">Comptes</option><option value="donnees">Données</option><option value="sauvegarde">Sauvegardes</option><option value="reglages">Réglages</option></select></div></div><p class="mut">Qui a fait quoi, et quand. Les mots de passe n\'y figurent jamais.</p><div class="adm-tablewrap"><table class="adm-table"><thead><tr><th>Date</th><th>Personne</th><th>Action</th><th>Détail</th><th>Adresse</th></tr></thead><tbody id="jrRows"></tbody></table></div><button class="btn small" id="jrMore" type="button" hidden>Voir plus ancien</button></div>';
    async function charger(reset) {
      if (reset) { avant = 0; A.$("jrRows").innerHTML = ""; }
      var l = await A.call("/api/audit?limit=50" + (avant ? "&before=" + avant : "") + (filtre ? "&action=" + encodeURIComponent(filtre) : ""));
      l.forEach(function (x) { var tr = document.createElement("tr"); tr.innerHTML = '<td class="mut">' + TS.fmt.datetime(x.t) + "</td><td></td><td></td><td></td><td class=\"mut\"></td>"; tr.children[1].textContent = x.acteur; tr.children[2].textContent = ACTIONS[x.action] || x.action; tr.children[3].textContent = x.detail; tr.children[4].textContent = x.adresse; if (x.action === "connexion.echec") tr.className = "bad"; A.$("jrRows").appendChild(tr); avant = x.id; });
      A.$("jrMore").hidden = l.length < 50; if (!l.length && reset) A.$("jrRows").innerHTML = '<tr><td colspan="5" class="mut">Aucune entrée.</td></tr>';
    }
    A.$("jrF").addEventListener("change", function () { filtre = this.value; charger(true); }); A.$("jrMore").addEventListener("click", function () { charger(false); });
    await charger(true);
  }

  async function sauvegardes(body) {
    var r = await A.call("/api/backups");
    body.innerHTML = '<div class="card"><div class="mon-pick-h"><h3>Sauvegardes</h3><button class="btn primary" id="bkNow" type="button">Créer une sauvegarde maintenant</button></div><p class="mut">TraceSon crée une copie vérifiée de la base au démarrage, chaque jour et à l\'arrêt. Les 30 dernières sont gardées dans <code></code>. Une copie sur le même ordinateur ne protège pas d\'une panne de cet ordinateur : copiez ce dossier sur un autre support, ou téléchargez les sauvegardes ci-dessous.</p><div class="adm-tablewrap"><table class="adm-table"><thead><tr><th>Fichier</th><th>Créée</th><th>Taille</th><th></th></tr></thead><tbody id="bkRows"></tbody></table></div><p class="msg" id="bkMsg" role="status"></p></div>' +
      '<div class="card"><h3>Restaurer une sauvegarde</h3><p class="mut">Par sécurité, la restauration se fait serveur arrêté, en ligne de commande : <code>python3 outils/restaurer_base.py donnees/sauvegardes/NOM.db</code>. L\'outil garde une copie de la base remplacée.</p></div>';
    body.querySelector("code").textContent = r.dossier;
    var tb = A.$("bkRows"); r.liste.forEach(function (b) {
      var tr = document.createElement("tr"); tr.innerHTML = "<td></td><td class=\"mut\">" + TS.fmt.datetime(b.t) + "</td><td class=\"mut\">" + TS.fmt.octets(b.taille) + "</td><td></td>"; tr.children[0].textContent = b.nom;
      if (r.telechargement) { var a = document.createElement("a"); a.className = "btn small"; a.textContent = "Télécharger"; a.href = "/api/backups/" + encodeURIComponent(b.nom); a.setAttribute("download", b.nom); tr.children[3].appendChild(a); }
      tb.appendChild(tr);
    });
    if (!r.liste.length) tb.innerHTML = '<tr><td colspan="4" class="mut">Aucune sauvegarde.</td></tr>';
    if (!r.telechargement) A.$("bkMsg").textContent = "Le téléchargement est coupé : TraceSon est ouvert par un lien distant.";
    A.$("bkNow").addEventListener("click", async function () { this.disabled = true; try { await A.call("/api/backups", {}); aller("sauvegardes"); } catch (e) { A.$("bkMsg").textContent = e.message; this.disabled = false; } });
  }

  async function etat(body) {
    var h = await A.call("/api/health"), tile = function (v, l, c) { return '<div class="tile ' + (c || "") + '"><b>' + v + "</b><span>" + l + "</span></div>"; };
    body.innerHTML = '<div class="tiles">' + tile("v" + h.version, "version") + tile(TS.fmt.duree(h.uptime_s), "serveur actif depuis") + tile(TS.fmt.octets(h.base_octets), "taille de la base") + tile(TS.fmt.octets(h.disque_libre), "espace disque libre", h.disque_libre < 1073741824 ? "bad" : "good") + '</div>' +
      '<div class="tiles">' + tile(TS.fmt.n(h.oeuvres), "œuvres") + tile(TS.fmt.n(h.artistes), "artistes") + tile(TS.fmt.n(h.releves), "relevés de surveillance") + tile(TS.fmt.n(h.radios), "radios dans l\'annuaire") + '</div>' +
      '<div class="card"><h3>Sécurité</h3><div class="adm-facts">' +
      fait("Comptes actifs", h.utilisateurs + ", dont " + h.sessions_actives + " session(s) ouverte(s)") + fait("Déconnexion automatique", "après " + TS.fmt.duree(h.inactivite_s) + " d\'inactivité") +
      fait("Dernière sauvegarde", h.derniere_sauvegarde ? TS.fmt.datetime(h.derniere_sauvegarde) + " (" + TS.fmt.depuis(h.derniere_sauvegarde) + ")" : "aucune", h.derniere_sauvegarde ? "" : "bad") + fait("Accès distant", h.acces_distant ? "activé : coordonnées des artistes et téléchargement des sauvegardes coupés" : "non (accès local uniquement)", h.acces_distant ? "mid" : "") +
      fait("Radios écoutées en même temps", "jusqu\'à " + h.radios_simultanees + " (réglable avec TRACESON_RADIOS_SIMULTANEES)") + '</div></div>';
  }
  function fait(k, v, c) { return '<div class="fact ' + (c || "") + '"><span>' + k + "</span><b>" + A.esc(v) + "</b></div>"; }

  async function reglages(body) {
    var r = await TS.reglages.load();
    body.innerHTML = '<div class="card"><h3>Organisme</h3><div class="adm-form" id="rgForm"></div></div>' +
      '<div class="card"><h3>Liste de radios de l\'organisme</h3><p class="mut">Enregistrez la liste de radios de ce poste pour que les autres postes puissent la charger (onglet Surveillance continue).</p><div class="dash-actions"><button class="btn" id="rgSaveList" type="button">Enregistrer la liste de ce poste</button></div><p class="msg" id="rgMsg" role="status"></p></div>';
    var f = A.$("rgForm"), nom = A.el("input"); nom.type = "text"; nom.maxLength = 60; nom.value = r.org_nom || ""; nom.placeholder = "Nom de l'organisme (affiché dans l'application)";
    var demo = A.el("input"); demo.type = "checkbox"; demo.checked = r.mode_demo === true;
    var dl = A.el("label", "chk"); dl.appendChild(demo); dl.appendChild(document.createTextNode(" Mode démonstration (morceaux d'exemple, radio simulée, direct simulé). À laisser désactivé en production."));
    var ok = A.el("button", "btn primary", "Enregistrer"); ok.type = "button";
    f.appendChild(ligne("Nom de l'organisme", nom)); f.appendChild(dl); f.appendChild(ok);
    ok.addEventListener("click", async function () { try { await TS.reglages.save({ org_nom: nom.value.trim(), mode_demo: demo.checked }); A.$("rgMsg").textContent = "Réglages enregistrés."; } catch (e) { A.$("rgMsg").textContent = e.message; } });
    A.$("rgSaveList").addEventListener("click", async function () { var c = TS.monitor ? TS.monitor.config() : null; if (!c || !c.ids.length) { A.$("rgMsg").textContent = "Ce poste n'a choisi aucune radio."; return; } try { await TS.reglages.save({ surveillance: { ids: c.ids, sec: c.sec, parallel: c.parallel, gap: c.gap } }); A.$("rgMsg").textContent = A.plural(c.ids.length, "radio enregistrée", "radios enregistrées") + " pour l'organisme."; } catch (e) { A.$("rgMsg").textContent = e.message; } });
  }
})();
