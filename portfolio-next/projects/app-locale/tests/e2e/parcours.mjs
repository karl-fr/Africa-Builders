// Parcours complet dans un vrai navigateur (Chrome) : compte, démonstration, surveillance, traçabilité, administration.
// Lancer : node tests/e2e/parcours.mjs   (nécessite Node 22 et google-chrome ; démarre son propre serveur sur une base temporaire)
// Les morceaux d'exemple (morceaux/*.mp3 et liste.json) doivent être présents.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { fileURLToPath } from "node:url";
import { open, sleep } from "./cdp.mjs";

const ICI = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const dossier = fs.mkdtempSync(path.join(os.tmpdir(), "traceson-e2e-"));
const port = await new Promise(r => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => r(p)); }); });
const srv = spawn("python3", [path.join(ICI, "serveur.py"), String(port)], { env: { ...process.env, TRACESON_DONNEES: path.join(dossier, "donnees") }, stdio: "ignore" });
await sleep(2500);
let echecs = 0;
const verifie = (cond, msg) => { console.log((cond ? "OK   " : "ECHEC") + " " + msg); if (!cond) echecs++; };

try {
  const extrait = fs.readFileSync(path.join(ICI, "morceaux", "Ops.mp3")).subarray(900000, 1350000).toString("base64");
  const a = await open(`http://127.0.0.1:${port}/index.html`, { w: 1440, h: 1000 });
  await sleep(2000);
  await a.ev(`document.querySelector('[data-t="home"]').click()`); await sleep(900);
  await a.ev(`(()=>{document.getElementById("suName").value="Admin e2e"; document.getElementById("suPw").value="MotDePasse-E2E-1"; document.getElementById("suPw2").value="MotDePasse-E2E-1"; document.querySelector("#authDlg .btn.primary").click();})()`); await sleep(2500);
  verifie(await a.ev(`document.body.innerText.includes("Admin e2e")`), "premier compte administrateur créé et connecté");
  verifie(await a.ev(`!document.getElementById("tab-admin").hidden`), "menu Administration visible pour l'administrateur");
  verifie(await a.ev(`document.getElementById("proHome").innerText.includes("Pour bien démarrer")`), "tableau de bord : étapes de démarrage");

  await a.ev(`fetch("/api/settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({mode_demo:true})})`); await sleep(400);
  await a.ev(`window.TSPro.reglages.load()`); await sleep(400);
  await a.ev(`document.getElementById("demo").click()`);
  for (let i = 0; i < 60; i++) { await sleep(2000); if (/chargée/.test(await a.ev(`document.getElementById("demoMsg").textContent`))) break; }
  verifie(await a.ev(`window.TSApp.songs.length`) === 9, "démonstration : 9 morceaux dans le catalogue");

  await a.ev(`(async()=>{ await window.TSApp.loadRadios();
    const raw = Uint8Array.from(atob("${extrait}"), c => c.charCodeAt(0)), orig = window.fetch.bind(window);
    window.fetch = function (u, o) { if (String(u).startsWith("/api/radio/lot")) { const n = String(u).match(/ids=([^&]*)/)[1].split(",").length, parts = [];
      for (let i = 0; i < n; i++) { const d = i === 0 ? raw : new Uint8Array(0), h = new DataView(new ArrayBuffer(7)); h.setUint16(0, i); h.setUint8(2, d.length ? 0 : 4); h.setUint32(3, d.length); parts.push(new Uint8Array(h.buffer), d); }
      return Promise.resolve(new Response(new Blob(parts), { status: 200 })); } return orig(u, o); };
    const c = window.TSPro.monitor.config(); c.ids = window.TSApp.radios().filter(r => r.pays === "BJ" && !r.hls).slice(0, 2).map(r => r.id); c.gap = 30; })()`);
  await a.ev(`document.querySelector('[data-t="rec"].nav-i').click()`); await sleep(1200);
  await a.ev(`document.getElementById("monGo").click()`);
  for (let i = 0; i < 20; i++) { await sleep(1500); if (await a.ev(`window.TSPro.monitor.state().found > 0`)) break; }
  verifie(await a.ev(`window.TSPro.monitor.state().found`) >= 1, "surveillance continue : un extrait de « Ops » est reconnu");
  await sleep(2500);
  verifie(await a.ev(`document.getElementById("monSide").hidden === false`), "pastille « Surveillance en cours » dans le menu");
  await a.ev(`document.getElementById("monStop").click()`); await sleep(500);

  await a.ev(`document.querySelector('[data-t="trace"].nav-i').click()`); await sleep(1200);
  const tab = await a.ev(`document.querySelector("#traceBody table")?.innerText || ""`);
  verifie(/Ops/.test(tab) && /Reconnue/.test(tab), "traçabilité : « Ops » au statut Reconnue");

  await a.ev(`document.querySelector('[data-t="home"].nav-i').click()`); await sleep(1800);
  verifie(/Ops/.test(await a.ev(`document.getElementById("dashTopO").innerText`)), "tableau de bord : « Ops » parmi les œuvres les plus diffusées");

  await a.ev(`document.querySelector('[data-t="admin"].nav-i').click()`); await sleep(1500);
  for (const k of ["comptes", "journal", "sauvegardes", "etat", "reglages"]) { await a.ev(`document.querySelector('[data-ad="${k}"]').click()`); await sleep(900); verifie(await a.ev(`document.getElementById("admBody").innerText.length`) > 40, "administration : onglet " + k); }
  verifie(a.logs.length === 0, "aucune erreur JavaScript" + (a.logs.length ? " : " + a.logs.join(" ") : ""));
  a.close();
} finally {
  srv.kill(); fs.rmSync(dossier, { recursive: true, force: true });
}
console.log(echecs ? echecs + " échec(s)" : "Tout est passé.");
process.exit(echecs ? 1 : 0);
