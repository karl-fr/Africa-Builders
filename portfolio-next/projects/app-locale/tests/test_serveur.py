"""Tests du serveur TraceSon : comptes, rôles, journal d'audit, sauvegardes, réglages, santé.
Lancer : python3 tests/test_serveur.py   (démarre un serveur isolé sur un port libre, avec une base temporaire)"""
import http.client, json, os, shutil, socket, subprocess, sys, tempfile, time, unittest

ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def port_libre():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Client:
    def __init__(self, port):
        self.port, self.cookie = port, ""

    def req(self, methode, chemin, corps=None, brut=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Cookie": self.cookie} if self.cookie else {}
        data = None
        if corps is not None:
            data = json.dumps(corps).encode(); h["Content-Type"] = "application/json"
        c.request(methode, chemin, data, h)
        r = c.getresponse(); body = r.read()
        sc = r.getheader("Set-Cookie")
        if sc:
            self.cookie = sc.split(";")[0]
        c.close()
        if brut:
            return r.status, body
        try:
            return r.status, json.loads(body or b"{}")
        except ValueError:
            return r.status, {}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = tempfile.mkdtemp(prefix="traceson-test-")
        cls.port = port_libre()
        env = dict(os.environ, TRACESON_DONNEES=os.path.join(cls.dossier, "donnees"))
        env.pop("TRACESON_CODE", None)
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ICI, "serveur.py"), str(cls.port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                socket.create_connection(("127.0.0.1", cls.port), 0.3).close(); break
            except OSError:
                time.sleep(0.2)
        cls.admin = Client(cls.port)
        st, _ = cls.admin.req("POST", "/api/setup", {"nom": "Administrateur", "pw": "MotDePasse-Admin-1"})
        assert st == 200, st

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(10)
        shutil.rmtree(cls.dossier, ignore_errors=True)

    def cree(self, nom, role):
        st, etat = self.admin.req("POST", "/api/users", {"nom": nom, "pw": "Temporaire-123", "role": role})
        self.assertEqual(st, 200, etat)
        uid = [u["id"] for u in etat["users"] if u["nom"] == nom][0]
        cl = Client(self.port)
        st, _ = cl.req("POST", "/api/login", {"id": uid, "pw": "Temporaire-123"})
        self.assertEqual(st, 200)
        st, _ = cl.req("POST", "/api/password", {"pw": "Nouveau-Mdp-456"})
        self.assertEqual(st, 200)
        return cl


class Comptes(Base):
    def test_premier_compte_unique(self):
        st, _ = Client(self.port).req("POST", "/api/setup", {"nom": "Autre", "pw": "MotDePasse-Autre-1"})
        self.assertEqual(st, 409)

    def test_etat_expose_roles_et_version(self):
        st, e = self.admin.req("GET", "/api/state")
        self.assertEqual(st, 200)
        self.assertIn("lecteur", e["roles"]); self.assertTrue(e["version"]); self.assertFalse(e["remote"])

    def test_base_inaccessible_par_http(self):
        st, _ = self.admin.req("GET", "/donnees/traceson.db", brut=True)
        self.assertEqual(st, 404)

    def test_mauvais_mot_de_passe_refuse(self):
        st, e = self.admin.req("GET", "/api/state")
        uid = e["me"]
        st, _ = Client(self.port).req("POST", "/api/login", {"id": uid, "pw": "faux-mot-de-passe"})
        self.assertEqual(st, 401)


class Roles(Base):
    def test_lecteur_consulte_mais_ne_modifie_pas(self):
        lect = self.cree("Lectrice", "lecteur")
        st, _ = lect.req("GET", "/api/data")
        self.assertEqual(st, 200)
        rev = lect.req("GET", "/api/data/revision")[1]["revision"]
        st, e = lect.req("POST", "/api/data", {"action": "put", "store": "artists", "record": {"id": "a1", "nom": "X"}, "expected_version": 0, "revision": rev})
        self.assertEqual(st, 403, e)
        st, _ = lect.req("POST", "/api/sensitive", {"artist_id": "a1"})
        self.assertEqual(st, 403)
        st, _ = lect.req("POST", "/api/monitor", {"id": "p1", "nom": "Poste"})
        self.assertEqual(st, 403)

    def test_agent_ecrit_mais_pas_admin(self):
        ag = self.cree("Agent un", "agent")
        rev = ag.req("GET", "/api/data/revision")[1]["revision"]
        st, e = ag.req("POST", "/api/data", {"action": "put", "store": "artists", "record": {"id": "a-agent", "nom": "Artiste test"}, "expected_version": 0, "revision": rev})
        self.assertEqual(st, 200, e)
        for chemin in ("/api/audit", "/api/health", "/api/backups"):
            self.assertEqual(ag.req("GET", chemin)[0], 403, chemin)
        self.assertEqual(ag.req("POST", "/api/settings", {"org_nom": "X"})[0], 403)
        self.assertEqual(ag.req("POST", "/api/users", {"nom": "Pirate", "pw": "Temporaire-123", "role": "admin"})[0], 403)

    def test_version_des_oeuvres(self):
        ag = self.cree("Agent version", "agent")
        v1 = ag.req("GET", "/api/data/songs-version")[1]
        rev = ag.req("GET", "/api/data/revision")[1]["revision"]
        ag.req("POST", "/api/data", {"action": "put", "store": "songs", "record": {"id": "s-test", "title": "Essai", "dur": 10, "fp": {"h": [], "t": []}}, "expected_version": 0, "revision": rev})
        v2 = ag.req("GET", "/api/data/songs-version")[1]
        self.assertNotEqual(v1, v2)

    def test_visiteur_non_connecte(self):
        v = Client(self.port)
        for chemin in ("/api/data", "/api/radios", "/api/settings", "/api/monitor"):
            self.assertEqual(v.req("GET", chemin)[0], 401, chemin)


class Radios(Base):
    def test_lot_refuse_sans_connexion(self):
        self.assertEqual(Client(self.port).req("GET", "/api/radio/lot?ids=r001&sec=5", brut=True)[0], 401)

    def test_lot_format_et_radio_inconnue(self):
        import struct
        st, corps = self.admin.req("GET", "/api/radio/lot?ids=inconnue-1,inconnue-2&sec=5", brut=True)
        self.assertEqual(st, 200)
        i, statut, n = struct.unpack(">HBI", corps[:7])
        self.assertEqual((i, statut, n), (0, 1, 0))   # statut 1 : radio inconnue

    def test_annuaire_expose_hls(self):
        st, liste = self.admin.req("GET", "/api/radios")
        self.assertEqual(st, 200)
        self.assertGreater(len(liste), 1000)
        self.assertTrue(any(r["hls"] for r in liste)); self.assertTrue(any(not r["hls"] for r in liste))

    def test_ouverture_https_sans_erreur_interne(self):
        """Régression : sous Python 3.14, l'ouverture HTTPS levait AttributeError. Une panne réseau (OSError) reste acceptable."""
        sys.path.insert(0, ICI)
        import importlib
        os.environ.setdefault("TRACESON_DONNEES", os.path.join(self.dossier, "donnees"))
        srv = importlib.import_module("serveur")
        try:
            srv.lire_flux("https://example.com/", 1)
        except (OSError, ValueError):
            pass


class AjoutRadio(Base):
    def test_ajout_par_admin_et_refus_adresse_locale(self):
        st, r = self.admin.req("POST", "/api/radios/add", {"nom": "Radio locale", "pays": "BJ", "flux": "http://127.0.0.1:8000/flux"})
        self.assertEqual(st, 422)   # adresse non publique refusée
        st, r = self.admin.req("POST", "/api/radios/add", {"nom": "", "pays": "BJ", "flux": "https://example.com/stream"})
        self.assertEqual(st, 422)
        ag = self.cree("Agent radios", "agent")
        st, _ = ag.req("POST", "/api/radios/add", {"nom": "X", "pays": "BJ", "flux": "https://example.com/x"})
        self.assertEqual(st, 403)


class Icy(unittest.TestCase):
    def test_reponse_icy_acceptee(self):
        """Une radio SHOUTcast répond « ICY 200 OK » : le serveur doit la lire comme du HTTP."""
        import importlib, threading
        os.environ.setdefault("TRACESON_DONNEES", tempfile.mkdtemp(prefix="traceson-icy-"))
        sys.path.insert(0, ICI)
        srv = importlib.import_module("serveur")
        ecoute = socket.socket(); ecoute.bind(("127.0.0.1", 0)); ecoute.listen(1)
        port = ecoute.getsockname()[1]

        def faux():
            c, _ = ecoute.accept(); c.recv(4096)
            c.sendall(b"ICY 200 OK\r\nicy-name: Radio test\r\nContent-Type: audio/mpeg\r\n\r\n" + b"\xff\xfb" * 5000); c.close()
        threading.Thread(target=faux, daemon=True).start()
        cx = srv.ConnexionHTTPepinglee("127.0.0.1:%d" % port, [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))], timeout=5)
        cx.request("GET", "/")
        rep = cx.getresponse()
        self.assertEqual(rep.status, 200)
        self.assertGreater(len(rep.read()), 1000)


class Admin(Base):
    def test_journal_audit(self):
        self.cree("Journalisé", "agent")
        st, lignes = self.admin.req("GET", "/api/audit?limit=100")
        self.assertEqual(st, 200)
        actions = {x["action"] for x in lignes}
        self.assertIn("compte.cree", actions); self.assertIn("compte.premier_admin", actions)
        self.assertNotIn("Temporaire-123", json.dumps(lignes))   # jamais de mot de passe

    def test_echec_de_connexion_journalise(self):
        _, e = self.admin.req("GET", "/api/state")
        Client(self.port).req("POST", "/api/login", {"id": e["me"], "pw": "pas-le-bon"})
        lignes = self.admin.req("GET", "/api/audit?action=connexion.echec")[1]
        self.assertTrue(lignes)

    def test_sauvegarde_a_la_demande(self):
        st, r = self.admin.req("POST", "/api/backups", {})
        self.assertEqual(st, 200, r)
        self.assertTrue(r["liste"])
        nom = r["liste"][0]["nom"]
        st, corps = self.admin.req("GET", "/api/backups/" + nom, brut=True)
        self.assertEqual(st, 200); self.assertTrue(corps.startswith(b"SQLite format 3"))
        self.assertEqual(self.admin.req("GET", "/api/backups/..%2Fserveur.py", brut=True)[0], 404)

    def test_reglages(self):
        st, r = self.admin.req("POST", "/api/settings", {"org_nom": "BUBEDRA test", "mode_demo": False})
        self.assertEqual(st, 200); self.assertEqual(r["org_nom"], "BUBEDRA test")
        self.assertEqual(self.admin.req("POST", "/api/settings", {"cle_inconnue": 1})[0], 422)
        self.assertEqual(self.admin.req("GET", "/api/settings")[1]["org_nom"], "BUBEDRA test")

    def test_sante(self):
        st, h = self.admin.req("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertGreater(h["radios"], 100); self.assertIn("base_octets", h)

    def test_poste_de_surveillance(self):
        st, _ = self.admin.req("POST", "/api/monitor", {"id": "poste-1", "nom": "Poste Cotonou", "etat": {"stations": 12}})
        self.assertEqual(st, 200)
        postes = self.admin.req("GET", "/api/monitor")[1]
        self.assertTrue(any(p["id"] == "poste-1" and p["actif"] for p in postes))

    def test_dernier_admin_protege(self):
        _, e = self.admin.req("GET", "/api/state")
        st, _ = self.admin.req("POST", "/api/users/" + e["me"], {"role": "agent"})
        self.assertEqual(st, 409)


if __name__ == "__main__":
    unittest.main(verbosity=2)
