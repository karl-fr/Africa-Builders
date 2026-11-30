# Serveur local de TraceSon.
# - Il demande au navigateur de ne rien garder en cache, pour qu'une nouvelle version s'affiche toujours.
# - Les comptes sont dans une base de données SQLite (donnees/traceson.db), donc les mêmes sur
#   l'ordinateur et sur un téléphone. La connexion et les mots de passe sont vérifiés ici.
# - Si la variable TRACESON_CODE est définie, toute visite qui ne vient pas de cet ordinateur
#   (par exemple par le lien téléphone) doit donner ce code comme mot de passe.
import array, base64, struct, hashlib, hmac, http.client, http.server, ipaddress, json, os, posixpath, secrets, shutil, signal, socket, sqlite3, sys, threading, time, urllib.parse, urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
os.chdir(ICI)
DONNEES = os.environ.get("TRACESON_DONNEES") or os.path.join(ICI, "donnees")
BASE = os.path.join(DONNEES, "traceson.db")
SAUVEGARDES = os.path.join(DONNEES, "sauvegardes")
PERSO = os.path.join(DONNEES, "radios_perso.json")
CODE = os.environ.get("TRACESON_CODE", "")
HLS_RESOURCE_KEY = secrets.token_bytes(32)
ITER = 150000
SESSION_MAX = int(float(os.environ.get("TRACESON_SESSION_MAX_H", "12")) * 3600)   # durée maximale d'une session (heures)
MAX_AUDIO_BYTES = 80 * 1024 * 1024
TAUX_AUDIO = 11025
ROLES = ("admin", "agent", "lecteur")   # lecteur : consultation seule
VERSION = "1.0.0"
DEMARRAGE = time.time()
REMOTE = bool(CODE)                      # accès par lien distant : fonctions sensibles coupées
SESSION_IDLE = int(os.environ.get("TRACESON_INACTIVITE", str(2 * 3600)))   # déconnexion après inactivité (secondes)
RADIOS_SIMULTANEES = max(3, min(128, int(os.environ.get("TRACESON_RADIOS_SIMULTANEES", "48"))))
PROXY = os.environ.get("TRACESON_PROXY", "") == "1"   # derrière un reverse proxy de confiance (HTTPS)
CLES_REGLAGES = ("org_nom", "mode_demo", "surveillance", "seuil_alerte_heures")

sessions = {}   # jeton -> (id utilisateur, expiration)
echecs = {}     # adresse client -> (tentatives récentes, bloqué jusqu'à, dernière activité)
verrou = threading.Lock()
sauvegarde_verrou = threading.Lock()


# ---- radios en ligne : le navigateur ne peut pas lire ces flux directement (CORS), le serveur les relaie.
# Seules les radios de radios.json sont accessibles : aucune adresse libre n'est acceptée.
_radios = None
places_radio = threading.BoundedSemaphore(RADIOS_SIMULTANEES)
places_hls = threading.BoundedSemaphore(RADIOS_SIMULTANEES)
places_lots = threading.BoundedSemaphore(8)   # requêtes « lot » simultanées, tous postes confondus


def verifier_url_flux(url, depuis=None):
    """Valide une URL et renvoie les adresses DNS publiques qui seront utilisées telles quelles."""
    try:
        p = urllib.parse.urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            raise ValueError("URL de flux refusée")
        if depuis and urllib.parse.urlsplit(depuis).scheme == "https" and p.scheme != "https":
            raise ValueError("Redirection HTTPS vers HTTP refusée")
        port = p.port or (443 if p.scheme == "https" else 80)
        resultats = socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)
        adresses = {x[4][0].split("%", 1)[0] for x in resultats}
        if not resultats or any(not ipaddress.ip_address(a).is_global for a in adresses):
            raise ValueError("Hôte de flux non public")
        return resultats
    except (OSError, ValueError) as e:
        raise ValueError("Hôte de flux invalide ou non public") from e


class RedirectionsFlux(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        verifier_url_flux(newurl, req.full_url)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def connecter_adresses(adresses, timeout, source_address):
    derniere_erreur = None
    for famille, type_socket, protocole, _, adresse in adresses:
        sock = socket.socket(famille, type_socket, protocole)
        try:
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(adresse)
            return sock
        except OSError as error:
            derniere_erreur = error
            sock.close()
    if derniere_erreur:
        raise derniere_erreur
    raise OSError("Aucune adresse publique utilisable")


class ReponseICY(http.client.HTTPResponse):
    """Les radios SHOUTcast anciennes répondent « ICY 200 OK » au lieu de « HTTP/1.0 200 OK » : on les accepte."""
    def _read_status(self):
        ligne = str(self.fp.readline(http.client._MAXLINE + 1), "iso-8859-1")
        if len(ligne) > http.client._MAXLINE:
            raise http.client.LineTooLong("status line")
        if not ligne:
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        if ligne.startswith("ICY "):
            ligne = "HTTP/1.0 " + ligne[4:]
        try:
            version, statut, raison = ligne.split(None, 2)
        except ValueError:
            try:
                version, statut = ligne.split(None, 1)
                raison = ""
            except ValueError:
                version = ""
        if not version.startswith("HTTP/"):
            self._close_conn()
            raise http.client.BadStatusLine(ligne)
        try:
            statut = int(statut)
        except ValueError:
            raise http.client.BadStatusLine(ligne)
        if statut < 100 or statut > 999:
            raise http.client.BadStatusLine(ligne)
        return version, statut, raison


class ConnexionHTTPepinglee(http.client.HTTPConnection):
    response_class = ReponseICY

    def __init__(self, host, adresses, **kwargs):
        self.adresses_epinglees = adresses
        super().__init__(host, **kwargs)

    def connect(self):
        self.sock = connecter_adresses(self.adresses_epinglees, self.timeout, self.source_address)


class ConnexionHTTPSepinglee(http.client.HTTPSConnection):
    response_class = ReponseICY

    def __init__(self, host, adresses, **kwargs):
        self.adresses_epinglees = adresses
        super().__init__(host, **kwargs)

    def connect(self):
        sock = connecter_adresses(self.adresses_epinglees, self.timeout, self.source_address)
        server_hostname = self._tunnel_host or self.host
        self.sock = self._context.wrap_socket(sock, server_hostname=server_hostname)


class HTTPFluxepingle(urllib.request.HTTPHandler):
    def http_open(self, req):
        adresses = verifier_url_flux(req.full_url)
        return self.do_open(lambda host, **kw: ConnexionHTTPepinglee(host, adresses, **kw), req)


class HTTPSFluxepingle(urllib.request.HTTPSHandler):
    def https_open(self, req):
        adresses = verifier_url_flux(req.full_url)
        return self.do_open(lambda host, **kw: ConnexionHTTPSepinglee(host, adresses, context=self._context, **kw), req)


def radios():
    global _radios
    if _radios is None:
        try:
            with open(os.path.join(ICI, "radios.json"), encoding="utf-8") as f:
                catalogue = json.load(f)
            if not isinstance(catalogue, list):
                raise ValueError("l’annuaire doit être une liste")
            try:   # radios ajoutées par l'administrateur de l'organisme
                with open(PERSO, encoding="utf-8") as f:
                    perso = json.load(f)
                if isinstance(perso, list):
                    catalogue = catalogue + perso
            except (OSError, ValueError):
                pass
        except (OSError, ValueError) as error:
            _radios = {}
            print("Annuaire radio illisible : " + str(error), flush=True)
            return _radios
        valides, invalides = {}, 0
        for row in catalogue:
            if not isinstance(row, dict):
                invalides += 1
                continue
            rid, country, name, stream = (row.get(k) for k in ("id", "pays", "nom", "flux"))
            try:
                parsed = urllib.parse.urlsplit(stream if isinstance(stream, str) else "")
                valide = (isinstance(rid, str) and 0 < len(rid) <= 120 and
                          isinstance(country, str) and len(country) == 2 and
                          isinstance(name, str) and name.strip() and len(name) <= 300 and
                          parsed.scheme in ("http", "https") and parsed.hostname and
                          not parsed.username and not parsed.password)
            except ValueError:
                valide = False
            if not valide or rid in valides:
                invalides += 1
                continue
            valides[rid] = row
        _radios = valides
        if invalides:
            print(f"Annuaire radio : {invalides} fiche(s) invalide(s) ignorée(s).", flush=True)
    return _radios


def valeurs_numeriques(value):
    """Convertit une liste ou un TypedArray sérialisé en séquence ordonnée."""
    if isinstance(value, list):
        return value
    if not isinstance(value, dict):
        return None
    try:
        keys = sorted((int(k) for k in value), key=int)
        if keys != list(range(len(keys))):
            return None
        return [value[str(k)] if str(k) in value else value[k] for k in keys]
    except (TypeError, ValueError):
        return None


def normaliser_chanson(row):
    """Sépare les échantillons PCM du JSON et normalise l'empreinte typée."""
    item = dict(row)
    audio = valeurs_numeriques(item.pop("audio", None))
    item.pop("audio_available", None)
    empreinte = item.get("fp")
    if isinstance(empreinte, dict):
        item["fp"] = {k: valeurs_numeriques(empreinte.get(k)) or [] for k in ("h", "t")}
    pcm = None
    if audio is not None:
        try:
            samples = array.array("f", (float(v) for v in audio))
            if sys.byteorder != "little":
                samples.byteswap()
            pcm = samples.tobytes()
        except (TypeError, ValueError, OverflowError):
            pcm = None
    return item, pcm


def ouvrir_flux(url, headers=None):
    """Ouvre un flux audio. Renvoie (réponse, type de contenu)."""
    verifier_url_flux(url)
    request_headers = {"User-Agent": "TraceSon/1.0", "Icy-MetaData": "0"}
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
    # Ne jamais désactiver la vérification TLS : un certificat invalide doit
    # faire échouer la connexion plutôt que d'exposer l'écoute à une interception.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        RedirectionsFlux(),
        HTTPFluxepingle(),
        HTTPSFluxepingle(),
    )
    resp = opener.open(req, timeout=8)
    return resp, resp.headers.get("Content-Type", "")


def jeton_ressource_hls(radio_id, url):
    payload = base64.urlsafe_b64encode(json.dumps([radio_id, url], separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(HLS_RESOURCE_KEY, payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + signature


def lire_jeton_ressource_hls(token):
    try:
        payload, signature = token.rsplit(".", 1)
        expected = hmac.new(HLS_RESOURCE_KEY, payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return None
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        value = json.loads(decoded)
        if (not isinstance(value, list) or len(value) != 2 or
                not isinstance(value[0], str) or not isinstance(value[1], str)):
            return None
        return value
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def lire_flux(url, sec, max_octets=3000000, assez=None):
    """Lit un flux pendant `sec` secondes au plus (ou jusqu'à `assez` octets). Renvoie (octets, type)."""
    resp, ctype = ouvrir_flux(url)
    try:
        data, t0 = bytearray(), time.time()
        while time.time() - t0 < sec and len(data) < max_octets:
            b = resp.read(4096)
            if not b:
                break
            data += b
            if assez and len(data) >= assez:
                break
        return bytes(data), ctype
    finally:
        resp.close()


places_ecoute = threading.BoundedSemaphore(4)


def base():
    os.makedirs(DONNEES, mode=0o700, exist_ok=True)
    try:
        os.chmod(DONNEES, 0o700)
    except OSError:
        pass
    c = sqlite3.connect(BASE, timeout=10)
    try:
        os.chmod(BASE, 0o600)
    except OSError:
        pass
    c.row_factory = sqlite3.Row
    c.execute(
        "CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, nom TEXT NOT NULL, role TEXT NOT NULL,"
        " salt TEXT NOT NULL, hash TEXT NOT NULL, created_at INTEGER, last_login INTEGER,"
        " disabled INTEGER DEFAULT 0, must_change INTEGER DEFAULT 0)"
    )
    c.execute("CREATE TABLE IF NOT EXISTS data_items (store TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, row_version INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(store,id))")
    c.execute("CREATE TABLE IF NOT EXISTS song_assets (song_id TEXT PRIMARY KEY, pcm BLOB NOT NULL, sample_rate INTEGER NOT NULL DEFAULT 11025)")
    if "row_version" not in {r[1] for r in c.execute("PRAGMA table_info(data_items)")}:
        c.execute("ALTER TABLE data_items ADD COLUMN row_version INTEGER NOT NULL DEFAULT 1")
    c.execute("CREATE TABLE IF NOT EXISTS data_meta (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)")
    c.execute("INSERT OR IGNORE INTO data_meta (id, revision) VALUES (1, 0)")
    c.execute("CREATE TABLE IF NOT EXISTS sensitive_access (id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT NOT NULL, artist_id TEXT NOT NULL, accessed_at INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER NOT NULL, actor_id TEXT, actor_nom TEXT, action TEXT NOT NULL, detail TEXT, adresse TEXT)")
    c.execute("CREATE INDEX IF NOT EXISTS audit_t ON audit_log(t)")
    c.execute("CREATE TABLE IF NOT EXISTS reglages (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL, modifie_le INTEGER NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS postes_surveillance (id TEXT PRIMARY KEY, nom TEXT NOT NULL, maj INTEGER NOT NULL, etat TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS radio_checks (radio_id TEXT PRIMARY KEY, stream_url TEXT NOT NULL, checked_at INTEGER NOT NULL, ok INTEGER NOT NULL, octets INTEGER NOT NULL DEFAULT 0)")
    c.commit()
    return c


def _sauvegarder_base():
    """Crée une copie SQLite cohérente, contrôle son intégrité et garde 30 jours."""
    os.makedirs(SAUVEGARDES, mode=0o700, exist_ok=True)
    try:
        os.chmod(SAUVEGARDES, 0o700)
    except OSError:
        pass
    stamp = time.strftime("%Y%m%d", time.localtime())
    final = os.path.join(SAUVEGARDES, "traceson-" + stamp + ".db")
    temp = final + ".tmp"
    source = target = None
    try:
        source = sqlite3.connect(BASE, timeout=30)
        taille = source.execute("PRAGMA page_count").fetchone()[0] * source.execute("PRAGMA page_size").fetchone()[0]
        reserve = 100 * 1024 * 1024
        libre = shutil.disk_usage(SAUVEGARDES).free
        if libre < taille + reserve:
            raise OSError("espace disque insuffisant pour la sauvegarde complète (100 Mo de réserve requis)")
        target = sqlite3.connect(temp, timeout=30)
        source.backup(target, pages=128, sleep=0.05)
        check = target.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise sqlite3.DatabaseError("copie SQLite invalide : " + str(check))
        target.commit()
        target.close(); target = None
        source.close(); source = None
        os.chmod(temp, 0o600)
        os.replace(temp, final)
        copies = sorted(os.path.join(SAUVEGARDES, name) for name in os.listdir(SAUVEGARDES) if name.startswith("traceson-") and name.endswith(".db"))
        for obsolete in copies[:-30]:
            os.unlink(obsolete)
        return final
    except Exception:
        if target:
            target.close()
        if source:
            source.close()
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def sauvegarder_base():
    with sauvegarde_verrou:
        return _sauvegarder_base()


def sauvegardes_quotidiennes(stop):
    while not stop.wait(24 * 60 * 60):
        try:
            path = sauvegarder_base()
            print("Sauvegarde TraceSon créée : " + path, flush=True)
        except Exception as e:
            print("Échec de la sauvegarde TraceSon : " + str(e), flush=True)


def hacher(mdp, salt):
    return base64.b64encode(hashlib.pbkdf2_hmac("sha256", mdp.encode("utf-8"), salt, ITER)).decode()


def nouveau_cred(mdp):
    salt = secrets.token_bytes(16)
    return base64.b64encode(salt).decode(), hacher(mdp, salt)


def verifie(u, mdp):
    return hmac.compare_digest(hacher(mdp, base64.b64decode(u["salt"])), u["hash"])


def erreur_nom(c, nom, sauf=None):
    nom = (nom or "").strip()
    if len(nom) < 2:
        return "Le nom doit avoir au moins 2 caractères."
    if len(nom) > 40:
        return "Le nom est trop long (40 caractères au plus)."
    for r in c.execute("SELECT id, nom FROM users"):
        if r["id"] != sauf and r["nom"].lower() == nom.lower():
            return "Ce nom est déjà utilisé."
    return ""


def erreur_mdp(mdp):
    return "Le mot de passe doit avoir au moins 8 caractères." if len(mdp or "") < 8 else ""


def venue_de_ici(headers):
    host = headers.get("Host", "").split(":")[0].lower().strip("[]")
    if "Cf-Ray" in headers or "Cf-Connecting-Ip" in headers:
        return False  # passé par Cloudflare : ce n'est pas une visite locale
    return host in ("127.0.0.1", "localhost", "::1")


def journal(c, moi, action, detail="", adresse=""):
    """Trace qui a fait quoi. Ne contient jamais de mot de passe."""
    try:
        c.execute("INSERT INTO audit_log(t,actor_id,actor_nom,action,detail,adresse) VALUES(?,?,?,?,?,?)",
                  (int(time.time() * 1000), moi["id"] if moi else None, moi["nom"] if moi else None, action, str(detail)[:500], adresse))
        c.execute("DELETE FROM audit_log WHERE id < (SELECT COALESCE(MAX(id),0) - 50000 FROM audit_log)")
        c.commit()
    except sqlite3.Error:
        pass


def lire_reglages(c):
    out = {}
    for cle, val in c.execute("SELECT cle, valeur FROM reglages"):
        try:
            out[cle] = json.loads(val)
        except ValueError:
            pass
    return out


def liste_sauvegardes():
    if not os.path.isdir(SAUVEGARDES):
        return []
    out = []
    for nom in sorted(os.listdir(SAUVEGARDES), reverse=True):
        if nom.endswith(".db") and not nom.endswith(".tmp"):
            st = os.stat(os.path.join(SAUVEGARDES, nom))
            out.append({"nom": nom, "taille": st.st_size, "t": int(st.st_mtime * 1000)})
    return out


class Refus(Exception):
    def __init__(self, code, msg):
        self.code, self.msg = code, msg


class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
            "object-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https:; font-src 'self'; connect-src 'self'; "
            "media-src 'self' blob:; worker-src 'self' blob:"
        )
        if self.headers.get("X-Forwarded-Proto") == "https":
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def log_message(self, fmt, *a):
        if "/api/" not in (self.path or ""):
            super().log_message(fmt, *a)

    # ---- accès distant protégé par le code
    def autorise(self):
        if not CODE or venue_de_ici(self.headers):
            return True
        a = self.headers.get("Authorization", "")
        if a.startswith("Basic "):
            try:
                mdp = base64.b64decode(a[6:]).decode("utf-8", "replace").split(":", 1)[1]
            except Exception:
                mdp = ""
            if hmac.compare_digest(mdp.encode(), CODE.encode()):
                return True
            time.sleep(1)  # ralentit les essais au hasard
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="TraceSon (code affiché dans le terminal)"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    # ---- fichiers : jamais la base ni le code du serveur
    def chemin_interdit(self):
        try:
            raw_path = urllib.parse.urlsplit(self.path).path
            decoded = urllib.parse.unquote(raw_path, errors="strict")
        except (UnicodeDecodeError, ValueError):
            return True
        if "\x00" in decoded or "\\" in decoded:
            return True
        path = posixpath.normpath("/" + decoded.lstrip("/"))
        segments = [part.casefold() for part in path.split("/") if part]
        return (bool(segments and segments[0] == "donnees") or
                any(part.startswith(".") for part in segments) or
                path.casefold().endswith((".py", ".db", ".ppt", ".pptx")))

    def list_directory(self, path):
        # Ne pas révéler les noms de fichiers internes par les URL de dossier.
        self.send_error(404, "Introuvable.")
        return None

    def do_GET(self):
        if not self.autorise():
            return
        if self.path.startswith("/api/"):
            return self.api("GET")
        if self.chemin_interdit():
            return self.json(404, {"erreur": "Introuvable."})
        super().do_GET()

    def do_HEAD(self):
        if not self.autorise():
            return
        if self.chemin_interdit():
            self.send_response(404)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        super().do_HEAD()

    def do_POST(self):
        if not self.autorise():
            return
        if self.path.startswith("/api/"):
            return self.api("POST")
        self.json(404, {"erreur": "Introuvable."})

    # ---- petite API JSON
    def json(self, code, obj, cookie=None):
        d = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(d)))
        if cookie is not None:
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" or "Cf-Ray" in self.headers else ""
            self.send_header("Set-Cookie", "ts_sess=%s; Path=/; HttpOnly; SameSite=Strict%s" % (cookie, secure))
        self.end_headers()
        self.wfile.write(d)

    def jeton(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ts_sess":
                return v
        return ""

    def adresse_client(self):
        # Le tunnel Cloudflare est le seul accès distant prévu. Son adresse client
        # est fiable quand la requête porte aussi son identifiant Cf-Ray.
        if "Cf-Ray" in self.headers:
            candidate = (self.headers.get("Cf-Connecting-Ip") or "").strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
        if PROXY and self.headers.get("X-Forwarded-For"):
            # derrière un proxy de confiance (Caddy, nginx) : l'adresse réelle est la dernière de la liste ajoutée par le proxy
            candidate = self.headers.get("X-Forwarded-For").split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
        return str(self.client_address[0])

    def courant(self, c):
        t = self.jeton()
        with verrou:
            s = sessions.get(t)
            if s and (s[1] < time.time() or time.time() - s[2] > SESSION_IDLE):
                sessions.pop(t, None)
                s = None
            elif s:
                sessions[t] = (s[0], s[1], time.time())
        if not s:
            return None
        r = c.execute("SELECT * FROM users WHERE id=?", (s[0],)).fetchone()
        return r if r and not r["disabled"] else None

    def etat(self, c, moi):
        admin = bool(moi and moi["role"] == "admin")
        out = []
        for r in c.execute("SELECT * FROM users ORDER BY nom COLLATE NOCASE"):
            u = {"id": r["id"], "nom": r["nom"], "role": r["role"], "disabled": bool(r["disabled"])}
            if admin or (moi and moi["id"] == r["id"]):
                u.update(lastLogin=r["last_login"], createdAt=r["created_at"], mustChange=bool(r["must_change"]))
            out.append(u)
        return {"users": out, "me": moi["id"] if moi else None, "remote": REMOTE, "version": VERSION, "roles": list(ROLES)}

    def api(self, methode):
        try:
            corps = {}
            binaire = None
            path = urllib.parse.urlsplit(self.path).path
            prefixe_audio = "/api/song-audio/"
            id_audio = None
            if path.startswith(prefixe_audio):
                id_audio = urllib.parse.unquote(path[len(prefixe_audio):])
                if not id_audio or "/" in id_audio or len(id_audio) > 200:
                    raise Refus(404, "Morceau introuvable.")
            if methode == "POST":
                n = int(self.headers.get("Content-Length") or 0)
                if id_audio is not None:
                    if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/octet-stream":
                        raise Refus(415, "Format audio refusé.")
                    if n <= 0 or n > MAX_AUDIO_BYTES or n % 4:
                        raise Refus(413 if n > MAX_AUDIO_BYTES else 400, "Taille audio incorrecte.")
                    binaire = self.rfile.read(n)
                    if len(binaire) != n:
                        raise Refus(400, "Fichier audio incomplet.")
                else:
                    if "application/json" not in self.headers.get("Content-Type", ""):
                        raise Refus(415, "Requête refusée.")
                    if n < 0 or n > 50 * 1024 * 1024:
                        raise Refus(413, "Requête trop grande.")
                    corps = json.loads(self.rfile.read(n) or b"{}")
            c = base()
            try:
                if id_audio is not None:
                    self.song_audio(c, methode, id_audio, binaire)
                else:
                    self.route(c, methode, path, corps)
            finally:
                c.close()
        except Refus as e:
            self.json(e.code, {"erreur": e.msg})
        except (ValueError, KeyError, TypeError):
            self.json(400, {"erreur": "Requête incorrecte."})
        except sqlite3.Error:
            self.json(500, {"erreur": "La base de données n'a pas répondu. Réessayez."})

    def song_audio(self, c, methode, song_id, pcm):
        moi = self.courant(c)
        if not moi:
            raise Refus(401, "Connexion nécessaire.")
        if moi["must_change"]:
            raise Refus(403, "Choisissez votre nouveau mot de passe avant de continuer.")
        song = c.execute("SELECT 1 FROM data_items WHERE store='songs' AND id=?", (song_id,)).fetchone()
        if not song:
            raise Refus(404, "Morceau introuvable.")
        if methode == "GET":
            row = c.execute("SELECT pcm FROM song_assets WHERE song_id=?", (song_id,)).fetchone()
            if not row:
                raise Refus(404, "Fichier audio indisponible sur le serveur.")
            data = row[0]
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
            return
        if moi["role"] == "lecteur":
            raise Refus(403, "Ce compte est en consultation seule : il ne peut rien modifier.")
        if methode != "POST" or pcm is None:
            raise Refus(404, "Introuvable.")
        c.execute(
            "INSERT INTO song_assets(song_id,pcm,sample_rate) VALUES(?,?,?) "
            "ON CONFLICT(song_id) DO UPDATE SET pcm=excluded.pcm,sample_rate=excluded.sample_rate",
            (song_id, sqlite3.Binary(pcm), TAUX_AUDIO),
        )
        c.commit()
        return self.json(200, {"ok": True, "octets": len(pcm)})

    def servir_ressource_hls(self, radio_id, url):
        if not places_hls.acquire(timeout=10):
            raise Refus(503, "Trop de segments HLS sont demandés en même temps.")
        try:
            return self._relayer_ressource_hls(radio_id, url)
        finally:
            places_hls.release()

    def _relayer_ressource_hls(self, radio_id, url):
        range_value = self.headers.get("Range", "")
        request_headers = {}
        if range_value:
            if not re.fullmatch(r"bytes=\d*-\d*", range_value):
                raise Refus(416, "Plage HLS incorrecte.")
            request_headers["Range"] = range_value
        try:
            response, content_type = ouvrir_flux(url, request_headers)
        except (OSError, ValueError, socket.timeout, urllib.error.URLError):
            raise Refus(502, "Une ressource de cette radio n'a pas répondu.")
        try:
            final_url = response.geturl()
            media_type = content_type.split(";", 1)[0].strip().lower()
            preview = response.read(16)
            is_playlist = (media_type in ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl") or
                           urllib.parse.urlsplit(final_url).path.lower().endswith((".m3u8", ".m3u")) or
                           preview.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"#EXTM3U"))
            if is_playlist:
                body = preview + response.read(2 * 1024 * 1024 + 1 - len(preview))
                if len(body) > 2 * 1024 * 1024:
                    raise Refus(502, "Playlist HLS trop volumineuse.")
                try:
                    playlist = body.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise Refus(502, "Playlist HLS illisible.")
                if not playlist.lstrip().startswith("#EXTM3U"):
                    raise Refus(502, "Réponse HLS incorrecte.")

                def proxy_url(upstream):
                    absolute = urllib.parse.urljoin(final_url, upstream.strip())
                    token = jeton_ressource_hls(radio_id, absolute)
                    return "/api/radio/hls-resource?token=" + token

                lines = []
                for line in playlist.splitlines():
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#"):
                        line = proxy_url(stripped)
                    elif stripped.startswith("#"):
                        line = re.sub(
                            r"URI=(['\"])(.*?)\1",
                            lambda match: "URI=" + match.group(1) + proxy_url(match.group(2)) + match.group(1),
                            line,
                            flags=re.IGNORECASE,
                        )
                    lines.append(line)
                data = ("\n".join(lines) + "\n").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            content_length = response.headers.get("Content-Length", "")
            if content_length.isdigit() and int(content_length) > 32 * 1024 * 1024:
                raise Refus(413, "Segment HLS trop volumineux.")
            self.send_response(response.status)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            if content_length.isdigit():
                self.send_header("Content-Length", content_length)
            for name in ("Content-Range", "Accept-Ranges"):
                value = response.headers.get(name)
                if value:
                    self.send_header(name, value)
            self.end_headers()
            total = len(preview)
            if preview:
                self.wfile.write(preview)
            while total < 32 * 1024 * 1024:
                chunk = response.read(min(65536, 32 * 1024 * 1024 - total))
                if not chunk:
                    break
                self.wfile.write(chunk)
                total += len(chunk)
        except (OSError, socket.timeout):
            pass
        finally:
            response.close()

    def radio(self, p, c):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        tout = radios()
        if p == "/api/radios/status":
            fichier = os.path.join(ICI, "radios_sync.json")
            try:
                with open(fichier, encoding="utf-8") as f:
                    statut = json.load(f)
                if not isinstance(statut, dict):
                    statut = {}
            except (OSError, ValueError):
                statut = {}
            return self.json(200, statut)
        if p == "/api/radios":
            champs = ("id", "pays", "nom", "codec", "debit", "site", "source", "source_url", "source_id", "source_last_check", "source_last_sync", "source_verified", "source_missing_from_directory_since", "source_reported_online", "sauti_id", "sauti_url", "sauti_last_check", "sauti_check_source", "sauti_catalogue_sync", "sauti_codec", "sauti_bitrate", "sauti_https", "sauti_hls", "sauti_missing_from_catalogue_since", "sauti_match_ambiguous")
            verifications = {row[0]: row for row in c.execute("SELECT radio_id,stream_url,checked_at,ok,octets FROM radio_checks")}
            resultats = []
            for radio in tout.values():
                item = {k: radio.get(k, "") for k in champs}
                item["hls"] = urllib.parse.urlsplit(radio["flux"]).path.lower().endswith(".m3u8")
                checked = verifications.get(radio["id"])
                if checked and checked[1] == radio["flux"]:
                    item.update(check_at=checked[2], check_ok=bool(checked[3]), check_bytes=checked[4])
                resultats.append(item)
            return self.json(200, resultats)
        if p == "/api/radio/lot":
            # Plusieurs radios en une seule requête : le navigateur n'ouvre que 6 connexions à la fois vers un même serveur,
            # c'est ce lot qui permet d'en écouter des dizaines en parallèle. Réponse : suite de blocs
            # (index sur 2 octets, statut sur 1 octet, longueur sur 4 octets, puis le son). Statut : 0 reçu, 1 radio inconnue,
            # 2 serveur occupé, 3 flux HLS non pris en charge, 4 radio muette.
            ids = [x for x in ((q.get("ids") or [""])[0]).split(",") if x][:32]
            if not ids:
                raise Refus(400, "Aucune radio demandée.")
            try:
                sec = max(5.0, min(40.0, float((q.get("sec") or ["20"])[0])))
            except ValueError:
                raise Refus(400, "Durée incorrecte.")
            if not places_lots.acquire(timeout=10):
                raise Refus(503, "Le serveur écoute déjà beaucoup de radios. Réessayez dans un instant.")
            resultats = [(1, b"")] * len(ids)

            def tache(i, rid):
                radio = tout.get(rid)
                if not radio:
                    return
                if urllib.parse.urlsplit(radio["flux"]).path.lower().endswith(".m3u8"):
                    resultats[i] = (3, b"")
                    return
                if not places_radio.acquire(timeout=25):
                    resultats[i] = (2, b"")
                    return
                try:
                    data, _ = lire_flux(radio["flux"], sec)
                    resultats[i] = (0, data) if len(data) >= 8000 else (4, b"")
                except (OSError, ValueError, socket.timeout):
                    resultats[i] = (4, b"")
                finally:
                    places_radio.release()
            threads = [threading.Thread(target=tache, args=(i, rid), daemon=True) for i, rid in enumerate(ids)]
            for th in threads:
                th.start()
            try:
                for th in threads:
                    th.join(sec + 40)
            finally:
                places_lots.release()
            corps = b"".join(struct.pack(">HBI", i, st_, len(d)) + d for i, (st_, d) in enumerate(resultats))
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(corps)
            except OSError:
                pass
            return
        if p == "/api/radio/hls-resource":
            decoded = lire_jeton_ressource_hls((q.get("token") or [""])[0])
            if not decoded or decoded[0] not in tout:
                raise Refus(404, "Ressource HLS inconnue.")
            return self.servir_ressource_hls(decoded[0], decoded[1])
        r = tout.get((q.get("id") or [""])[0])
        if not r:
            raise Refus(404, "Radio inconnue.")
        if p == "/api/radio/hls":
            if not urllib.parse.urlsplit(r["flux"]).path.lower().endswith(".m3u8"):
                raise Refus(415, "Cette radio n'utilise pas une playlist HLS.")
            return self.servir_ressource_hls(r["id"], r["flux"])
        if p == "/api/radio/check":
            if not places_radio.acquire(timeout=15):
                raise Refus(503, "Trop de radios écoutées en même temps. Réessayez.")
            t0 = time.time()
            try:
                data, ctype = lire_flux(r["flux"], 4, assez=16000)
            except (OSError, ValueError, socket.timeout) as e:
                checked_at = int(time.time() * 1000)
                c.execute("INSERT INTO radio_checks(radio_id,stream_url,checked_at,ok,octets) VALUES(?,?,?,?,0) ON CONFLICT(radio_id) DO UPDATE SET stream_url=excluded.stream_url,checked_at=excluded.checked_at,ok=excluded.ok,octets=0", (r["id"], r["flux"], checked_at, 0))
                c.commit()
                return self.json(200, {"ok": False, "erreur": type(e).__name__, "checked_at": checked_at})
            finally:
                places_radio.release()
            media_type = ctype.split(";", 1)[0].strip().lower()
            type_audio = media_type.startswith("audio/") or media_type in ("application/octet-stream", "application/ogg")
            ok = len(data) >= 8000 and type_audio
            checked_at = int(time.time() * 1000)
            c.execute("INSERT INTO radio_checks(radio_id,stream_url,checked_at,ok,octets) VALUES(?,?,?,?,?) ON CONFLICT(radio_id) DO UPDATE SET stream_url=excluded.stream_url,checked_at=excluded.checked_at,ok=excluded.ok,octets=excluded.octets", (r["id"], r["flux"], checked_at, int(ok), len(data)))
            c.commit()
            return self.json(200, {"ok": ok, "octets": len(data), "type_audio": type_audio, "checked_at": checked_at, "ms": int((time.time() - t0) * 1000)})
        if p not in ("/api/radio/capture", "/api/radio/listen"):
            raise Refus(404, "Introuvable.")
        # capture : une tranche de `sec` secondes ; listen : écoute continue (15 minutes au plus).
        # Le son est envoyé au fur et à mesure, sans attendre la fin.
        ecoute = p == "/api/radio/listen"
        try:
            sec = 900.0 if ecoute else max(1.0, min(40.0, float((q.get("sec") or ["20"])[0])))
        except ValueError:
            raise Refus(400, "Durée incorrecte.")
        sem = places_ecoute if ecoute else places_radio
        if not sem.acquire(timeout=0 if ecoute else 15):
            raise Refus(503, "Trop de radios écoutées en même temps. Réessayez.")
        try:
            try:
                resp, ctype = ouvrir_flux(r["flux"])
            except (OSError, ValueError, socket.timeout):
                raise Refus(502, "Cette radio ne répond pas.")
            try:
                self.send_response(200)
                self.send_header("Content-Type", ctype or "audio/mpeg")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                t0, total = time.time(), 0
                while time.time() - t0 < sec and total < (3000000 if not ecoute else 200000000):
                    b = resp.read(4096)
                    if not b:
                        break
                    self.wfile.write(b)
                    total += len(b)
            except (OSError, ValueError, socket.timeout):
                pass  # le navigateur a fermé la connexion, ou le flux s'est coupé
            finally:
                resp.close()
        finally:
            sem.release()

    def servir_fichier(self, chemin, nom):
        taille = os.path.getsize(chemin)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(taille))
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % nom.replace('"', ""))
        self.end_headers()
        with open(chemin, "rb") as f:
            while True:
                b_ = f.read(1 << 16)
                if not b_:
                    break
                self.wfile.write(b_)

    def ouvre_session(self, c, uid):
        t = secrets.token_urlsafe(32)
        with verrou:
            sessions[t] = (uid, time.time() + SESSION_MAX, time.time())
        c.execute("UPDATE users SET last_login=? WHERE id=?", (int(time.time() * 1000), uid))
        c.commit()
        return t

    def route(self, c, methode, p, b):
        moi = self.courant(c)
        admin = bool(moi and moi["role"] == "admin")
        if moi and moi["must_change"] and not (
            (methode == "GET" and p == "/api/state") or
            (methode == "POST" and p in ("/api/password", "/api/logout"))
        ):
            raise Refus(403, "Choisissez votre nouveau mot de passe avant de continuer.")
        if methode == "GET" and p == "/api/state":
            return self.json(200, self.etat(c, moi))
        if methode == "GET" and p == "/api/data":
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            names = ("songs", "artists", "sessions", "docs")
            out, versions = {}, {}
            assets = {r[0] for r in c.execute("SELECT song_id FROM song_assets")}
            migrés = 0
            for name in names:
                rows = list(c.execute("SELECT id,payload,row_version FROM data_items WHERE store=? ORDER BY id", (name,)))
                out[name] = []
                versions[name] = {}
                for r in rows:
                    item = json.loads(r[1])
                    version = r[2]
                    if name == "songs":
                        item, pcm = normaliser_chanson(item)
                        if pcm is not None and r[0] not in assets:
                            c.execute("INSERT OR IGNORE INTO song_assets(song_id,pcm,sample_rate) VALUES(?,?,?)", (r[0], sqlite3.Binary(pcm), TAUX_AUDIO))
                            assets.add(r[0])
                        payload = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                        if payload != r[1]:
                            version += 1
                            c.execute("UPDATE data_items SET payload=?,row_version=? WHERE store='songs' AND id=?", (payload, version, r[0]))
                            migrés += 1
                        item["audio_available"] = r[0] in assets
                    if name == "artists" and not admin:
                        item["tel_present"] = bool(item.get("tel"))
                        item["pieceNum_present"] = bool(item.get("pieceNum"))
                        item.pop("tel", None)
                        item.pop("pieceNum", None)
                        item["_sensitive_redacted"] = True
                    out[name].append(item)
                    versions[name][r[0]] = version
            revision = c.execute("SELECT revision FROM data_meta WHERE id=1").fetchone()[0]
            if migrés:
                revision += 1
                c.execute("UPDATE data_meta SET revision=? WHERE id=1", (revision,))
                c.commit()
            return self.json(200, {"revision": revision, "stores": out, "versions": versions})
        if methode == "GET" and p == "/api/data/songs-version":   # change quand une œuvre est ajoutée, modifiée ou retirée
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            n, v = c.execute("SELECT COUNT(*), COALESCE(SUM(row_version),0) FROM data_items WHERE store='songs'").fetchone()
            return self.json(200, {"n": n, "v": v})
        if methode == "GET" and p == "/api/data/revision":
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            return self.json(200, {"revision": c.execute("SELECT revision FROM data_meta WHERE id=1").fetchone()[0]})
        if methode == "GET" and p == "/api/sensitive-access":
            if not admin:
                raise Refus(403, "Historique réservé à l'administrateur.")
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            artist_id = (q.get("artist_id") or [""])[0]
            rows = c.execute("SELECT u.nom, a.accessed_at FROM sensitive_access a LEFT JOIN users u ON u.id=a.actor_id WHERE a.artist_id=? ORDER BY a.accessed_at DESC LIMIT 100", (artist_id,))
            return self.json(200, [{"nom": r[0] or "Compte supprimé", "t": r[1]} for r in rows])
        if methode == "GET" and p.startswith("/api/radio"):
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            return self.radio(p, c)
        if methode == "GET" and p == "/api/settings":
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            return self.json(200, lire_reglages(c))
        if methode == "GET" and p == "/api/monitor":
            if not moi:
                raise Refus(401, "Connexion nécessaire.")
            maintenant = int(time.time() * 1000)
            out = []
            for r_ in c.execute("SELECT id, nom, maj, etat FROM postes_surveillance WHERE maj > ? ORDER BY nom", (maintenant - 24 * 3600 * 1000,)):
                try:
                    etat = json.loads(r_["etat"])
                except ValueError:
                    etat = {}
                out.append({"id": r_["id"], "nom": r_["nom"], "maj": r_["maj"], "actif": maintenant - r_["maj"] < 3 * 60 * 1000, "etat": etat})
            return self.json(200, out)
        if methode == "GET" and p in ("/api/audit", "/api/health", "/api/backups") or (methode == "GET" and p.startswith("/api/backups/")):
            if not admin:
                raise Refus(403, "Réservé à l'administrateur.")
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if p == "/api/audit":
                try:
                    limite = max(1, min(200, int((q.get("limit") or ["50"])[0])))
                    avant = int((q.get("before") or ["0"])[0]) or 1 << 60
                except ValueError:
                    raise Refus(400, "Paramètre incorrect.")
                filtre = (q.get("action") or [""])[0][:40]
                sql, args = "SELECT id,t,actor_nom,action,detail,adresse FROM audit_log WHERE id < ?", [avant]
                if filtre:
                    sql += " AND action LIKE ?"
                    args.append(filtre + "%")
                sql += " ORDER BY id DESC LIMIT ?"
                args.append(limite)
                return self.json(200, [{"id": x[0], "t": x[1], "acteur": x[2] or "Système", "action": x[3], "detail": x[4] or "", "adresse": x[5] or ""} for x in c.execute(sql, args)])
            if p == "/api/health":
                comptes = {n: c.execute("SELECT COUNT(*) FROM data_items WHERE store=?", (n,)).fetchone()[0] for n in ("songs", "artists", "sessions")}
                libre = shutil.disk_usage(DONNEES).free
                sauv = liste_sauvegardes()
                with verrou:
                    actives = len(sessions)
                return self.json(200, {
                    "version": VERSION, "demarre": int(DEMARRAGE * 1000), "uptime_s": int(time.time() - DEMARRAGE),
                    "base_octets": os.path.getsize(BASE) if os.path.exists(BASE) else 0, "disque_libre": libre,
                    "sauvegardes": len(sauv), "derniere_sauvegarde": sauv[0]["t"] if sauv else None,
                    "utilisateurs": c.execute("SELECT COUNT(*) FROM users WHERE disabled=0").fetchone()[0],
                    "sessions_actives": actives, "oeuvres": comptes["songs"], "artistes": comptes["artists"], "releves": comptes["sessions"],
                    "radios": len(radios()), "acces_distant": REMOTE, "radios_simultanees": RADIOS_SIMULTANEES, "inactivite_s": SESSION_IDLE,
                })
            if p == "/api/backups":
                return self.json(200, {"liste": liste_sauvegardes(), "dossier": SAUVEGARDES, "telechargement": not REMOTE})
            if REMOTE:
                raise Refus(403, "Le téléchargement d'une sauvegarde est coupé quand TraceSon est ouvert par un lien distant.")
            nom = urllib.parse.unquote(p[len("/api/backups/"):])
            if nom not in {x["nom"] for x in liste_sauvegardes()}:
                raise Refus(404, "Sauvegarde introuvable.")
            journal(c, moi, "sauvegarde.telechargee", nom, self.adresse_client())
            return self.servir_fichier(os.path.join(SAUVEGARDES, nom), nom)
        if methode != "POST":
            raise Refus(404, "Introuvable.")

        if p == "/api/setup":  # premier compte : vérification et création atomiques
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise Refus(409, "Un compte existe déjà.")
            nom, mdp = str(b.get("nom", "")).strip(), str(b.get("pw", ""))
            e = erreur_nom(c, nom) or erreur_mdp(mdp)
            if e:
                c.rollback()
                raise Refus(422, e)
            salt, h = nouveau_cred(mdp)
            uid = "u" + secrets.token_hex(5)
            c.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,0,0)", (uid, nom, "admin", salt, h, int(time.time() * 1000), None))
            t = self.ouvre_session(c, uid)
            journal(c, c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone(), "compte.premier_admin", nom, self.adresse_client())
            return self.json(200, self.etat(c, c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()), cookie=t)

        if p == "/api/login":
            uid, mdp = str(b.get("id", "")), str(b.get("pw", ""))
            client = self.adresse_client()
            maintenant = time.time()
            with verrou:
                n, jusqua, derniere = echecs.get(client, (0, 0, 0))
                if maintenant - derniere > 15 * 60:
                    n, jusqua = 0, 0
                if jusqua > maintenant:
                    raise Refus(429, "Trop d'essais depuis cet appareil. Réessayez dans %d secondes." % (jusqua - maintenant + 1))
                n += 1
                jusqua = maintenant + 30 if n >= 5 else 0
                echecs[client] = (n, jusqua, maintenant)
            u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not u or u["disabled"] or not verifie(u, mdp):
                journal(c, None, "connexion.echec", (u["nom"] if u else "compte inconnu"), client)
                if n >= 5:
                    raise Refus(401, "Mot de passe incorrect. Trop d'essais : attendez 30 secondes.")
                time.sleep(0.4)
                raise Refus(401, "Mot de passe incorrect.")
            with verrou:
                echecs.pop(client, None)
            t = self.ouvre_session(c, uid)
            journal(c, u, "connexion", "", client)
            return self.json(200, self.etat(c, c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()), cookie=t)

        if p == "/api/logout":
            if moi:
                journal(c, moi, "deconnexion", "", self.adresse_client())
            with verrou:
                sessions.pop(self.jeton(), None)
            return self.json(200, {"ok": True}, cookie="; Max-Age=0")

        if not moi:
            raise Refus(401, "Connexion nécessaire.")

        if p == "/api/sensitive":
            if moi["role"] == "lecteur" or REMOTE:
                raise Refus(403, "Les coordonnées de l'artiste ne sont pas disponibles avec ce compte ou par un accès distant.")
            artist_id = b.get("artist_id")
            if not isinstance(artist_id, str):
                raise Refus(422, "Artiste incorrect.")
            row = c.execute("SELECT payload FROM data_items WHERE store='artists' AND id=?", (artist_id,)).fetchone()
            if not row:
                raise Refus(404, "Artiste introuvable.")
            artist = json.loads(row[0])
            c.execute("INSERT INTO sensitive_access(actor_id,artist_id,accessed_at) VALUES(?,?,?)", (moi["id"], artist_id, int(time.time() * 1000)))
            c.commit()
            return self.json(200, {"tel": artist.get("tel", ""), "pieceNum": artist.get("pieceNum", "")})

        if p == "/api/data":
            names = ("songs", "artists", "sessions", "docs")
            action = b.get("action")
            if moi["role"] == "lecteur":
                raise Refus(403, "Ce compte est en consultation seule : il ne peut rien modifier.")
            if action == "replace" and not admin:
                raise Refus(403, "Seul un administrateur peut restaurer une sauvegarde.")
            try:
                expected = int(b.get("revision"))
            except (TypeError, ValueError):
                raise Refus(400, "Version de données incorrecte.")
            c.execute("BEGIN IMMEDIATE")
            revision = c.execute("SELECT revision FROM data_meta WHERE id=1").fetchone()[0]
            if action in ("replace", "merge", "clear") and expected != revision:
                c.rollback()
                raise Refus(409, "Le catalogue a changé sur un autre appareil. Rechargez la page avant de continuer.")
            if action == "put":
                store, row = b.get("store"), b.get("record")
                if store not in names or not isinstance(row, dict) or not isinstance(row.get("id"), str) or len(row["id"]) > 200:
                    c.rollback()
                    raise Refus(422, "Enregistrement incorrect.")
                pcm = None
                if store == "songs":
                    row, pcm = normaliser_chanson(row)
                try:
                    expected_version = int(b.get("expected_version", 0))
                except (TypeError, ValueError):
                    c.rollback()
                    raise Refus(400, "Version de l'enregistrement incorrecte.")
                current = c.execute("SELECT row_version FROM data_items WHERE store=? AND id=?", (store, row["id"])).fetchone()
                actual_version = current[0] if current else 0
                if expected_version != actual_version:
                    c.rollback()
                    raise Refus(409, "Cet élément a été modifié par un autre agent. Rechargez la page pour récupérer la dernière version.")
                payload = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                if store == "artists" and not admin and current:
                    existing = json.loads(c.execute("SELECT payload FROM data_items WHERE store=? AND id=?", (store, row["id"])).fetchone()[0])
                    for private_field in ("tel", "pieceNum"):
                        if private_field in existing:
                            row[private_field] = existing[private_field]
                        else:
                            row.pop(private_field, None)
                    row.pop("tel_present", None)
                    row.pop("pieceNum_present", None)
                    row.pop("_sensitive_redacted", None)
                    payload = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
                new_version = actual_version + 1
                c.execute("INSERT INTO data_items(store,id,payload,row_version) VALUES(?,?,?,?) ON CONFLICT(store,id) DO UPDATE SET payload=excluded.payload,row_version=excluded.row_version", (store, row["id"], payload, new_version))
                if store == "songs" and pcm is not None:
                    c.execute("INSERT INTO song_assets(song_id,pcm,sample_rate) VALUES(?,?,?) ON CONFLICT(song_id) DO UPDATE SET pcm=excluded.pcm,sample_rate=excluded.sample_rate", (row["id"], sqlite3.Binary(pcm), TAUX_AUDIO))
            elif action == "delete":
                store, key = b.get("store"), b.get("id")
                if store not in names or not isinstance(key, str):
                    c.rollback()
                    raise Refus(422, "Suppression incorrecte.")
                try:
                    expected_version = int(b.get("expected_version", 0))
                except (TypeError, ValueError):
                    c.rollback()
                    raise Refus(400, "Version de l'enregistrement incorrecte.")
                current = c.execute("SELECT row_version FROM data_items WHERE store=? AND id=?", (store, key)).fetchone()
                if (current[0] if current else 0) != expected_version:
                    c.rollback()
                    raise Refus(409, "Cet élément a été modifié par un autre agent. Rechargez la page pour récupérer la dernière version.")
                c.execute("DELETE FROM data_items WHERE store=? AND id=?", (store, key))
                if store == "songs":
                    c.execute("DELETE FROM song_assets WHERE song_id=?", (key,))
            elif action == "clear":
                store = b.get("store")
                if store not in names or not admin:
                    c.rollback()
                    raise Refus(403, "Action réservée à l'administrateur.")
                c.execute("DELETE FROM data_items WHERE store=?", (store,))
                if store == "songs":
                    c.execute("DELETE FROM song_assets")
            elif action == "replace":
                stores = b.get("stores")
                if not isinstance(stores, dict) or any(not isinstance(stores.get(name), list) for name in names):
                    c.rollback()
                    raise Refus(422, "Sauvegarde incorrecte.")
                if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for name in names for row in stores[name]):
                    c.rollback()
                    raise Refus(422, "Enregistrement incorrect dans la sauvegarde.")
                c.execute("DELETE FROM data_items")
                c.execute("DELETE FROM song_assets")
                for name in names:
                    for row in stores[name]:
                        pcm = None
                        if name == "songs":
                            row, pcm = normaliser_chanson(row)
                        c.execute("INSERT INTO data_items(store,id,payload,row_version) VALUES(?,?,?,1)", (name, row["id"], json.dumps(row, ensure_ascii=False, separators=(",", ":"))))
                        if name == "songs" and pcm is not None:
                            c.execute("INSERT INTO song_assets(song_id,pcm,sample_rate) VALUES(?,?,?) ON CONFLICT(song_id) DO UPDATE SET pcm=excluded.pcm,sample_rate=excluded.sample_rate", (row["id"], sqlite3.Binary(pcm), TAUX_AUDIO))
                c.execute("DELETE FROM song_assets WHERE song_id NOT IN (SELECT id FROM data_items WHERE store='songs')")
            elif action == "merge":
                stores = b.get("stores")
                if not isinstance(stores, dict) or any(not isinstance(stores.get(name), list) for name in names):
                    c.rollback()
                    raise Refus(422, "Données à importer incorrectes.")
                if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for name in names for row in stores[name]):
                    c.rollback()
                    raise Refus(422, "Enregistrement incorrect dans les données à importer.")
                for name in names:
                    for row in stores[name]:
                        pcm = None
                        if name == "songs":
                            row, pcm = normaliser_chanson(row)
                        c.execute("INSERT OR IGNORE INTO data_items(store,id,payload,row_version) VALUES(?,?,?,1)", (name, row["id"], json.dumps(row, ensure_ascii=False, separators=(",", ":"))))
                        if name == "songs" and pcm is not None:
                            c.execute("INSERT OR IGNORE INTO song_assets(song_id,pcm,sample_rate) VALUES(?,?,?)", (row["id"], sqlite3.Binary(pcm), TAUX_AUDIO))
            else:
                c.rollback()
                raise Refus(422, "Action de synchronisation inconnue.")
            revision += 1
            c.execute("UPDATE data_meta SET revision=? WHERE id=1", (revision,))
            c.commit()
            if action in ("clear", "replace", "merge"):
                journal(c, moi, "donnees." + action, str(b.get("store") or ""), self.adresse_client())
            elif action == "delete" and b.get("store") in ("songs", "artists"):
                journal(c, moi, "donnees.suppression", "%s %s" % (b.get("store"), str(b.get("id"))[:60]), self.adresse_client())
            result = {"revision": revision}
            if action == "put":
                result["version"] = new_version
            return self.json(200, result)

        if p == "/api/password":  # changer son propre mot de passe
            neuf, ancien = str(b.get("pw", "")), str(b.get("old", ""))
            if not moi["must_change"] and not verifie(moi, ancien):
                raise Refus(422, "Le mot de passe actuel est incorrect.")
            e = erreur_mdp(neuf)
            if e:
                raise Refus(422, e)
            salt, h = nouveau_cred(neuf)
            c.execute("UPDATE users SET salt=?, hash=?, must_change=0 WHERE id=?", (salt, h, moi["id"]))
            c.commit()
            journal(c, moi, "compte.mot_de_passe", "", self.adresse_client())
            current_token = self.jeton()
            with verrou:
                for token, session in list(sessions.items()):
                    if session[0] == moi["id"] and token != current_token:
                        sessions.pop(token, None)
            return self.json(200, self.etat(c, c.execute("SELECT * FROM users WHERE id=?", (moi["id"],)).fetchone()))

        if p == "/api/monitor":  # un poste de surveillance signale qu'il tourne
            if moi["role"] == "lecteur":
                raise Refus(403, "Ce compte est en consultation seule.")
            pid, nom = str(b.get("id", ""))[:40], str(b.get("nom", "Poste"))[:60]
            etat = b.get("etat") if isinstance(b.get("etat"), dict) else {}
            if not pid:
                raise Refus(422, "Poste incorrect.")
            c.execute("INSERT INTO postes_surveillance(id,nom,maj,etat) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET nom=excluded.nom,maj=excluded.maj,etat=excluded.etat",
                      (pid, nom, int(time.time() * 1000), json.dumps(etat)[:20000]))
            c.commit()
            return self.json(200, {"ok": True})

        if not admin:
            raise Refus(403, "Réservé à l'administrateur.")

        if p == "/api/settings":  # réglages de l'organisme (administrateur)
            for cle, val in b.items():
                if cle not in CLES_REGLAGES:
                    raise Refus(422, "Réglage inconnu : " + str(cle)[:30])
                dump = json.dumps(val)
                if len(dump) > 200000:
                    raise Refus(413, "Réglage trop grand.")
                c.execute("INSERT INTO reglages(cle,valeur,modifie_le) VALUES(?,?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur,modifie_le=excluded.modifie_le", (cle, dump, int(time.time() * 1000)))
            c.commit()
            journal(c, moi, "reglages.modifies", ", ".join(sorted(b.keys()))[:200], self.adresse_client())
            return self.json(200, lire_reglages(c))

        if p == "/api/radios/add":  # ajouter une radio qui n'est pas dans l'annuaire
            nom, pays, flux, site = str(b.get("nom", "")).strip(), str(b.get("pays", "")).strip().upper(), str(b.get("flux", "")).strip(), str(b.get("site", "")).strip()[:300]
            if not nom or len(nom) > 120 or len(pays) != 2 or not pays.isalpha():
                raise Refus(422, "Indiquez le nom de la radio et son pays (code à deux lettres, par exemple BJ).")
            try:
                verifier_url_flux(flux)
            except ValueError:
                raise Refus(422, "Cette adresse de flux n'est pas acceptée : elle doit être une adresse http ou https publique.")
            try:
                with open(PERSO, encoding="utf-8") as f:
                    perso = json.load(f)
                if not isinstance(perso, list):
                    perso = []
            except (OSError, ValueError):
                perso = []
            if any(x.get("flux") == flux for x in perso) or any(x.get("flux") == flux for x in radios().values()):
                raise Refus(409, "Cette radio est déjà dans la liste.")
            rid = "p%03d" % (len(perso) + 1)
            perso.append({"id": rid, "pays": pays, "nom": nom, "codec": "", "debit": 0, "site": site, "flux": flux, "source": "Ajout par l'organisme"})
            tmp = PERSO + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(perso, f, ensure_ascii=False, indent=1)
            os.replace(tmp, PERSO)
            global _radios
            _radios = None
            journal(c, moi, "radio.ajoutee", "%s (%s)" % (nom, pays), self.adresse_client())
            return self.json(200, {"id": rid})

        if p == "/api/backups":  # sauvegarde à la demande
            try:
                chemin = sauvegarder_base()
            except Exception as e:
                raise Refus(500, "La sauvegarde a échoué : " + str(e)[:150])
            journal(c, moi, "sauvegarde.creee", os.path.basename(chemin), self.adresse_client())
            return self.json(200, {"liste": liste_sauvegardes(), "dossier": SAUVEGARDES, "telechargement": not REMOTE})

        if p == "/api/users":  # créer un compte
            nom, mdp, role = str(b.get("nom", "")).strip(), str(b.get("pw", "")), str(b.get("role", "agent"))
            e = erreur_nom(c, nom) or erreur_mdp(mdp) or ("" if role in ROLES else "Rôle inconnu.")
            if e:
                raise Refus(422, e)
            salt, h = nouveau_cred(mdp)
            c.execute("INSERT INTO users VALUES (?,?,?,?,?,?,?,0,1)", ("u" + secrets.token_hex(5), nom, role, salt, h, int(time.time() * 1000), None))
            c.commit()
            journal(c, moi, "compte.cree", "%s (%s)" % (nom, role), self.adresse_client())
            return self.json(200, self.etat(c, moi))

        if p.startswith("/api/users/"):  # modifier un compte : rôle, activation, mot de passe temporaire
            uid = p.rsplit("/", 1)[1]
            u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not u:
                raise Refus(404, "Compte introuvable.")
            dernier = u["role"] == "admin" and not u["disabled"] and c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND disabled=0").fetchone()[0] == 1
            if "role" in b:
                if b["role"] not in ROLES:
                    raise Refus(422, "Rôle inconnu.")
                if dernier and b["role"] != "admin":
                    raise Refus(409, "Il faut garder au moins un administrateur actif.")
                c.execute("UPDATE users SET role=? WHERE id=?", (b["role"], uid))
            if "disabled" in b:
                if b["disabled"] and (dernier or uid == moi["id"]):
                    raise Refus(409, "Ce compte ne peut pas être désactivé.")
                c.execute("UPDATE users SET disabled=? WHERE id=?", (1 if b["disabled"] else 0, uid))
                if b["disabled"]:
                    with verrou:
                        for t in [t for t, s in sessions.items() if s[0] == uid]:
                            sessions.pop(t, None)
            if "pw" in b:
                if uid == moi["id"]:
                    raise Refus(422, "Pour votre compte, utilisez « Changer mon mot de passe ».")
                e = erreur_mdp(str(b["pw"]))
                if e:
                    raise Refus(422, e)
                salt, h = nouveau_cred(str(b["pw"]))
                c.execute("UPDATE users SET salt=?, hash=?, must_change=1 WHERE id=?", (salt, h, uid))
                with verrou:
                    for token, session in list(sessions.items()):
                        if session[0] == uid:
                            sessions.pop(token, None)
            c.commit()
            journal(c, moi, "compte.modifie", "%s : %s" % (u["nom"], ", ".join(k for k in ("role", "disabled", "pw") if k in b)), self.adresse_client())
            return self.json(200, self.etat(c, c.execute("SELECT * FROM users WHERE id=?", (moi["id"],)).fetchone()))

        raise Refus(404, "Introuvable.")


if __name__ == "__main__":
    base().close()
    try:
        print("Sauvegarde TraceSon créée : " + sauvegarder_base(), flush=True)
    except Exception as e:
        print("Échec de la sauvegarde TraceSon au démarrage : " + str(e), flush=True)
    stop_sauvegardes = threading.Event()
    threading.Thread(target=sauvegardes_quotidiennes, args=(stop_sauvegardes,), daemon=True).start()
    HOTE = os.environ.get("TRACESON_HOTE", "127.0.0.1")
    if HOTE not in ("127.0.0.1", "localhost", "::1"):
        print("ATTENTION : TraceSon écoute sur " + HOTE + ". Mettez-le derrière HTTPS (voir DEPLOIEMENT.md) et un pare-feu.", flush=True)
    serveur = http.server.ThreadingHTTPServer((HOTE, int(sys.argv[1])), H)
    def arret_propre(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, arret_propre)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_sauvegardes.set()
        serveur.server_close()
        try:
            print("Sauvegarde TraceSon créée : " + sauvegarder_base(), flush=True)
        except Exception as e:
            print("Échec de la sauvegarde TraceSon à l'arrêt : " + str(e), flush=True)
