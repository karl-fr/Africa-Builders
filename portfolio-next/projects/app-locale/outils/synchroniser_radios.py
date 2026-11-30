#!/usr/bin/env python3
"""Actualise radios.json avec plusieurs annuaires publics de flux radio.

Usage : python3 outils/synchroniser_radios.py [--dry-run]
Les radios absentes de la source sont signalées mais jamais supprimées.
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "radios.json"
MANIFEST = ROOT / "radios_sync.json"
PAYS_AFRICAINS = "DZ AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ EG GQ ER SZ ET GA GM GH GN GW KE LS LR LY MG MW ML MR MU MA MZ NA NE NG RW ST SN SC SL SO ZA SS SD TZ TG TN UG EH ZM ZW".split()
PAYS_AFRICAINS.extend(("RE", "YT", "SH"))  # Réunion, Mayotte et Sainte-Hélène.
API = "https://de1.api.radio-browser.info/json/stations/bycountrycodeexact/{}"
VERIFIED_ROOT = "https://raw.githubusercontent.com/eyalev/verified-radio-streams/main/"
VERIFIED_INDEX = VERIFIED_ROOT + "stations/index.json"
IPRD_ROOT = "https://iprd-org.github.io/iprd/site_data/by_country/"
SAUTI_API = "https://api.sautifm.co"
SAUTI_SITE = "https://sautifm.co"


def maintenant():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def cle_flux(url):
    return re.sub(r"[;/]+$", "", (url or "").strip()).casefold()


def cle_nom(name):
    value = unicodedata.normalize("NFD", (name or "").casefold())
    return "".join(c for c in value if unicodedata.category(c) != "Mn").strip()


def cle_nom_comparable(name):
    """Normalise ponctuation et espaces sans supprimer les alphabets non latins."""
    value = cle_nom(name)
    return " ".join(re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).split())


def recuperer(code):
    req = urllib.request.Request(API.format(code), headers={
        "User-Agent": "TraceSon/1.0 (African radio directory sync)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=20) as response:
        stations = json.load(response)
    if not isinstance(stations, list):
        raise ValueError("réponse du répertoire invalide")
    return [s for s in stations if isinstance(s, dict) and s.get("stationuuid") and s.get("name") and s.get("url_resolved")]


def recuperer_avec_reessais(code):
    for tentative in range(3):
        try:
            return recuperer(code)
        except (OSError, ValueError, urllib.error.URLError):
            if tentative == 2:
                raise
            time.sleep(2 * (tentative + 1))


def collecter_en_parallele(items, cle, fonction, workers=4):
    """Télécharge en parallèle, puis rend résultats et erreurs dans l'ordre d'origine."""
    resultats, erreurs = {}, {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [(item, pool.submit(fonction, item)) for item in items]
        for item, future in futures:
            identifiant = cle(item)
            try:
                resultats[identifiant] = future.result()
            except (OSError, ValueError, urllib.error.URLError) as error:
                erreurs[identifiant] = error
    return resultats, erreurs


def recuperer_iprd(code):
    """Lit la playlist M3U IPRD d'un pays et ne garde que les flux audio directs HTTP(S)."""
    req = urllib.request.Request(IPRD_ROOT + code.lower() + ".m3u", headers={
        "User-Agent": "TraceSon/1.0 (African radio directory sync)",
        "Accept": "audio/x-mpegurl, text/plain",
    })
    with urllib.request.urlopen(req, timeout=12) as response:
        contenu = response.read(2 * 1024 * 1024 + 1)
    if len(contenu) > 2 * 1024 * 1024:
        raise ValueError("playlist trop volumineuse")
    pending = None
    rows = []
    for line in contenu.decode("utf-8-sig", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            guillemets = False
            separateur = -1
            for i, char in enumerate(line):
                if char == '"':
                    guillemets = not guillemets
                elif char == "," and not guillemets:
                    separateur = i
                    break
            pending = line[separateur + 1:].strip() if separateur >= 0 else None
        elif line and not line.startswith("#") and pending:
            try:
                url = urllib.parse.urlsplit(line)
                valide = url.scheme in ("http", "https") and url.hostname and not url.username and not url.password
                if url.path.lower().endswith((".m3u", ".m3u8", ".pls", ".xspf", ".asx")):
                    valide = False
            except ValueError:
                valide = False
            if valide:
                rows.append((pending, line))
            pending = None
        elif line and not line.startswith("#"):
            pending = None
    return rows


def requete_sauti(path):
    req = urllib.request.Request(SAUTI_API + path, headers={
        "User-Agent": "TraceSon/1.0 (bounded public station catalogue sync)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=20) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError("réponse Sauti invalide")
    return data


def recuperer_sauti_pays(code):
    rows, offset, total = [], 0, None
    while total is None or offset < total:
        path = "/v1/stations?" + urllib.parse.urlencode({"country": code, "limit": 100, "offset": offset, "sort": "verified"})
        data = requete_sauti(path)
        items, page = data.get("items"), data.get("page")
        if not isinstance(items, list) or not isinstance(page, dict):
            raise ValueError("page Sauti invalide")
        rows.extend(item for item in items if isinstance(item, dict) and item.get("id") and item.get("name") and item.get("country_code") == code)
        total = page.get("total")
        next_offset = page.get("next_offset")
        if not isinstance(total, int) or total < 0:
            raise ValueError("total Sauti invalide")
        if not page.get("has_more"):
            break
        if not isinstance(next_offset, int) or next_offset <= offset or next_offset > 50000 or not items:
            raise ValueError("pagination Sauti invalide")
        offset = next_offset
        time.sleep(0.35)
    if total is not None and len(rows) != total:
        raise ValueError(f"page Sauti incomplète ({len(rows)}/{total})")
    return rows


def convertir_iprd(code, name, stream, sync_at):
    identifiant = hashlib.sha256((code + "\n" + cle_nom(name) + "\n" + cle_flux(stream)).encode("utf-8")).hexdigest()[:32]
    return {
        "pays": code,
        "nom": name,
        "codec": "",
        "debit": 0,
        "site": "",
        "flux": stream,
        "source": "IPRD",
        "source_url": IPRD_ROOT + code.lower() + ".m3u",
        "source_id": "iprd:" + code + ":" + identifiant,
        "source_last_sync": sync_at,
    }


def recuperer_flux_verifies():
    """Lit les fiches africaines du jeu de données public, une fois testées en HTTPS."""
    try:
        req = urllib.request.Request(VERIFIED_INDEX, headers={"User-Agent": "TraceSon/1.0 (African radio directory sync)"})
        with urllib.request.urlopen(req, timeout=30) as response:
            index = json.load(response)
    except (OSError, ValueError, urllib.error.URLError) as error:
        return [], [], [], str(error)
    if not isinstance(index, dict) or not isinstance(index.get("countries"), list):
        return [], [], [], "index de pays invalide"
    pays = [c for c in index.get("countries", []) if c.get("continent") == "africa" and c.get("code") and c.get("json")]
    def recuperer_pays(country):
        req = urllib.request.Request(VERIFIED_ROOT + country["json"], headers={"User-Agent": "TraceSon/1.0 (African radio directory sync)"})
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("stations"), list):
            raise ValueError("liste de stations invalide")
        return [station for station in data["stations"]
                if isinstance(station, dict) and station.get("id") and station.get("name") and station.get("stream")]

    recuperes, erreurs = collecter_en_parallele(pays, lambda c: c["code"], recuperer_pays)
    rows, indisponibles = [], []
    for country in pays:
        code = country["code"]
        if code in erreurs:
            indisponibles.append(code)
            print(f"Verified radio streams/{code}: collecte impossible ({erreurs[code]})")
            continue
        rows.extend((code, station) for station in recuperes[code])
    return pays, rows, indisponibles, ""


def convertir_flux_verifie(code, station, sync_at):
    return {
        "pays": code,
        "nom": station["name"].strip(),
        "codec": (station.get("codec") or "").upper(),
        "debit": station.get("bitrate") or 0,
        "site": station.get("url") or "",
        "flux": station["stream"].strip(),
        "source": "Verified radio streams",
        "source_url": "https://github.com/eyalev/verified-radio-streams",
        "source_id": "verified:" + code + ":" + station["id"],
        "source_verified": station.get("verified", ""),
        "source_last_sync": sync_at,
    }


def mettre_a_jour(station, code, sync_at):
    last_check = (station.get("lastchecktime") or "").strip()
    if last_check and "T" not in last_check:
        last_check = last_check.replace(" ", "T") + "Z"
    return {
        "pays": code,
        "nom": station["name"].strip(),
        "codec": (station.get("codec") or "").upper(),
        "debit": station.get("bitrate") or 0,
        "site": station.get("homepage") or "",
        "flux": station["url_resolved"].strip(),
        "source": "Radio Browser",
        "source_url": "https://www.radio-browser.info/",
        "source_id": station["stationuuid"],
        "source_last_check": last_check,
        "source_reported_online": station.get("lastcheckok") == 1,
        "source_last_sync": sync_at,
    }


def ecrire_atomiquement(path, data):
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="collecte et affiche le bilan sans modifier radios.json")
    args = parser.parse_args()
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    if not isinstance(catalogue, list) or any(not isinstance(r, dict) for r in catalogue):
        parser.error("radios.json doit contenir une liste d'objets")

    by_source_id = {r.get("source_id"): r for r in catalogue if r.get("source_id")}
    sync_at = maintenant()
    vus = set()
    pays_ok = set()
    comptes_pays = {}
    indisponibles = []
    ajouts = actualisations = doublons = absents = 0
    id_deja_utilises = {str(r.get("id", "")) for r in catalogue}

    radios_browser, erreurs_browser = collecter_en_parallele(
        PAYS_AFRICAINS, lambda code: code, recuperer_avec_reessais
    )
    for code in PAYS_AFRICAINS:
        if code in erreurs_browser:
            indisponibles.append(code)
            print(f"{code}: collecte impossible ({erreurs_browser[code]})")
            continue
        stations = radios_browser[code]

        pays_ok.add(code)
        comptes_pays[code] = 0
        for station in stations:
            sid = station["stationuuid"]
            if sid in vus:
                doublons += 1
                continue
            vus.add(sid)
            row_data = mettre_a_jour(station, code, sync_at)
            comptes_pays[code] += 1
            existing = by_source_id.get(sid)
            if existing:
                existing.update(row_data)
                existing.pop("source_missing_from_directory_since", None)
                actualisations += 1
                continue

            name_key = (code, cle_nom(row_data["nom"]))
            stream_key = (code, cle_flux(row_data["flux"]))
            if any((r.get("pays"), cle_nom(r.get("nom"))) == name_key or
                   (r.get("pays"), cle_flux(r.get("flux"))) == stream_key for r in catalogue):
                doublons += 1
                continue

            number = len(catalogue) + 1
            station_id = f"r{number:03d}"
            while station_id in id_deja_utilises:
                number += 1
                station_id = f"r{number:03d}"
            id_deja_utilises.add(station_id)
            catalogue.append({"id": station_id, **row_data})
            by_source_id[sid] = catalogue[-1]
            ajouts += 1

    pays_verifies, flux_verifies, pays_verifies_indisponibles, erreur_index_verifies = recuperer_flux_verifies()
    pays_verifies_ok = set(country["code"] for country in pays_verifies) - set(pays_verifies_indisponibles)
    verified_seen = set()
    verified_added = verified_updated = verified_duplicates = verified_missing = 0
    verified_counts = {country["code"]: 0 for country in pays_verifies}
    for code, station in flux_verifies:
        key = (code, station["id"])
        if key in verified_seen:
            verified_duplicates += 1
            continue
        verified_seen.add(key)
        row_data = convertir_flux_verifie(code, station, sync_at)
        verified_counts[code] += 1
        existing = by_source_id.get(row_data["source_id"])
        if existing:
            existing.update(row_data)
            existing.pop("source_missing_from_directory_since", None)
            verified_updated += 1
            continue
        name_key = (code, cle_nom(row_data["nom"]))
        stream_key = (code, cle_flux(row_data["flux"]))
        if any((r.get("pays"), cle_nom(r.get("nom"))) == name_key or
               (r.get("pays"), cle_flux(r.get("flux"))) == stream_key for r in catalogue):
            verified_duplicates += 1
            continue
        number = len(catalogue) + 1
        station_id = f"r{number:03d}"
        while station_id in id_deja_utilises:
            number += 1
            station_id = f"r{number:03d}"
        id_deja_utilises.add(station_id)
        catalogue.append({"id": station_id, **row_data})
        by_source_id[row_data["source_id"]] = catalogue[-1]
        verified_added += 1

    iprd_ok = set()
    iprd_failed = []
    iprd_seen = set()
    iprd_returned = iprd_added = iprd_updated = iprd_duplicates = iprd_missing = 0
    iprd_resultats, iprd_erreurs = collecter_en_parallele(
        PAYS_AFRICAINS, lambda code: code, recuperer_iprd
    )
    for code in PAYS_AFRICAINS:
        if code in iprd_erreurs:
            iprd_failed.append(code)
            print(f"IPRD/{code}: collecte impossible ({iprd_erreurs[code]})")
            continue
        stations = iprd_resultats[code]
        iprd_ok.add(code)
        iprd_returned += len(stations)
        for name, stream in stations:
            row_data = convertir_iprd(code, name, stream, sync_at)
            sid = row_data["source_id"]
            iprd_seen.add(sid)
            existing = by_source_id.get(sid)
            if existing:
                existing.update(row_data)
                existing.pop("source_missing_from_directory_since", None)
                iprd_updated += 1
                continue
            name_key = (code, cle_nom(row_data["nom"]))
            stream_key = (code, cle_flux(row_data["flux"]))
            if any((r.get("pays"), cle_nom(r.get("nom"))) == name_key or
                   (r.get("pays"), cle_flux(r.get("flux"))) == stream_key for r in catalogue):
                iprd_duplicates += 1
                continue
            number = len(catalogue) + 1
            station_id = f"r{number:03d}"
            while station_id in id_deja_utilises:
                number += 1
                station_id = f"r{number:03d}"
            id_deja_utilises.add(station_id)
            catalogue.append({"id": station_id, **row_data})
            by_source_id[sid] = catalogue[-1]
            iprd_added += 1

    sauti_index_error = ""
    try:
        sauti_countries = requete_sauti("/v1/countries").get("items")
        if not isinstance(sauti_countries, list):
            raise ValueError("index des pays Sauti invalide")
        sauti_counts = {row.get("code"): row.get("station_count", 0) for row in sauti_countries if isinstance(row, dict)}
    except (OSError, ValueError, urllib.error.URLError) as error:
        sauti_countries, sauti_counts, sauti_index_error = [], {}, str(error)
    sauti_requested = [code for code in PAYS_AFRICAINS if sauti_counts.get(code, 0)]
    sauti_resultats, sauti_erreurs = collecter_en_parallele(
        sauti_requested, lambda code: code, recuperer_sauti_pays, workers=2
    )
    sauti_ok = set(sauti_resultats)
    sauti_failed = sorted(sauti_erreurs)
    for code in sauti_failed:
        print(f"Sauti/{code}: collecte impossible ({sauti_erreurs[code]})")
    sauti_present = set()
    sauti_check_dates = []
    catalogue_par_nom = {}
    for row in catalogue:
        key = (row.get("pays"), cle_nom_comparable(row.get("nom", "")))
        if key[1]:
            catalogue_par_nom.setdefault(key, []).append(row)
    sauti_pairs = []
    sauti_id_counts = {}
    for code in sauti_requested:
        for station in sauti_resultats.get(code, []):
            sauti_id = station["id"]
            sauti_present.add((code, sauti_id))
            sauti_id_counts[sauti_id] = sauti_id_counts.get(sauti_id, 0) + 1
            key = (code, cle_nom_comparable(station["name"]))
            candidates = catalogue_par_nom.get(key, [])
            if len(candidates) != 1:
                continue
            sauti_pairs.append((station, candidates[0]))
    par_radio = {}
    for station, row in sauti_pairs:
        par_radio.setdefault(row["id"], []).append(station)
    sauti_fields = (
        "sauti_id", "sauti_url", "sauti_last_check", "sauti_check_source",
        "sauti_catalogue_sync", "sauti_codec", "sauti_bitrate", "sauti_https", "sauti_hls",
    )
    for row in catalogue:
        code, previous_id = row.get("pays"), row.get("sauti_id")
        if code not in sauti_ok:
            continue
        for field in sauti_fields:
            row.pop(field, None)
        row.pop("sauti_match_ambiguous", None)
        if previous_id and (code, previous_id) not in sauti_present:
            row.setdefault("sauti_missing_from_catalogue_since", sync_at)
        elif previous_id:
            row.pop("sauti_missing_from_catalogue_since", None)
            row["sauti_match_ambiguous"] = True

    sauti_matched = set()
    for station, row in sauti_pairs:
        sauti_id = station["id"]
        if len(par_radio[row["id"]]) != 1 or sauti_id_counts[sauti_id] != 1:
            row["sauti_match_ambiguous"] = True
            continue
        verification = station.get("stream_verification") or {}
        quality = station.get("stream_quality") or {}
        capabilities = station.get("stream_capabilities") or {}
        row.update({
            "sauti_id": sauti_id,
            "sauti_url": SAUTI_SITE + "/stations/" + station["slug"] if station.get("slug") else SAUTI_SITE + "/stations/" + sauti_id,
            "sauti_last_check": verification.get("checked_at", ""),
            "sauti_check_source": verification.get("source", ""),
            "sauti_catalogue_sync": station.get("synced_at", ""),
            "sauti_codec": quality.get("codec", ""),
            "sauti_bitrate": quality.get("bitrate_kbps", 0),
            "sauti_https": capabilities.get("has_https", False),
            "sauti_hls": capabilities.get("has_hls", False),
        })
        row.pop("sauti_match_ambiguous", None)
        row.pop("sauti_missing_from_catalogue_since", None)
        sauti_matched.add(sauti_id)
        if verification.get("checked_at"):
            sauti_check_dates.append(verification["checked_at"])

    for row in catalogue:
        if row.get("source") == "Radio Browser" and row.get("pays") in pays_ok:
            sid = row.get("source_id")
            if sid not in vus:
                row.setdefault("source_missing_from_directory_since", sync_at)
                absents += 1
        elif row.get("source") == "Verified radio streams":
            code = row.get("pays")
            if code in pays_verifies_ok and row.get("source_id") not in {"verified:" + code + ":" + sid for c, sid in verified_seen if c == code}:
                row.setdefault("source_missing_from_directory_since", sync_at)
                verified_missing += 1
        elif row.get("source") == "IPRD" and row.get("pays") in iprd_ok:
            if row.get("source_id") not in iprd_seen:
                row.setdefault("source_missing_from_directory_since", sync_at)
                iprd_missing += 1

    if not args.dry_run:
        ecrire_atomiquement(CATALOGUE, catalogue)
        manifeste = {
            "version": 1,
            "source": "Radio Browser",
            "sourceUrl": "https://www.radio-browser.info/",
            "syncedAt": sync_at,
            "countriesRequested": PAYS_AFRICAINS,
            "countriesSucceeded": sorted(pays_ok),
            "countriesFailed": indisponibles,
            "countriesWithStations": sorted(code for code, count in comptes_pays.items() if count),
            "verifiedSource": "Verified radio streams",
            "verifiedSourceUrl": "https://github.com/eyalev/verified-radio-streams",
            "verifiedIndexFailed": bool(erreur_index_verifies),
            "verifiedCountriesRequested": sorted(country["code"] for country in pays_verifies),
            "verifiedCountriesSucceeded": sorted(set(country["code"] for country in pays_verifies) - set(pays_verifies_indisponibles)),
            "verifiedCountriesFailed": pays_verifies_indisponibles,
            "verifiedStationsReturned": len(flux_verifies),
            "verifiedChecksOldest": min((station.get("verified", "") for _, station in flux_verifies if station.get("verified")), default=""),
            "verifiedChecksNewest": max((station.get("verified", "") for _, station in flux_verifies if station.get("verified")), default=""),
            "verifiedStationsAdded": verified_added,
            "verifiedStationsUpdated": verified_updated,
            "verifiedStationsMissingFromSource": verified_missing,
            "verifiedDuplicatesSkipped": verified_duplicates,
            "iprdSource": "International Public Radio Directory",
            "iprdSourceUrl": "https://github.com/iprd-org/iprd",
            "iprdCountriesRequested": PAYS_AFRICAINS,
            "iprdCountriesSucceeded": sorted(iprd_ok),
            "iprdCountriesFailed": iprd_failed,
            "iprdStationsReturned": iprd_returned,
            "iprdStationsAdded": iprd_added,
            "iprdStationsUpdated": iprd_updated,
            "iprdStationsMissingFromSource": iprd_missing,
            "iprdDuplicatesSkipped": iprd_duplicates,
            "sautiSource": "Sauti public API",
            "sautiSourceUrl": "https://sautifm.co/terms",
            "sautiIndexFailed": bool(sauti_index_error),
            "sautiIndexError": sauti_index_error,
            "sautiCountriesRequested": sauti_requested,
            "sautiCountriesSucceeded": sorted(sauti_ok),
            "sautiCountriesFailed": sauti_failed,
            "sautiStationsReturned": sum(len(rows) for rows in sauti_resultats.values()),
            "sautiStationsMatched": len(sauti_matched),
            "sautiStationsUnmatchedOrAmbiguous": sum(len(rows) for rows in sauti_resultats.values()) - len(sauti_matched),
            "sautiChecksOldest": min(sauti_check_dates, default=""),
            "sautiChecksNewest": max(sauti_check_dates, default=""),
            "curatedStations": sum(1 for row in catalogue if row.get("source") == "Site de la station" or str(row.get("source_id", "")).startswith("curated:")),
            "stationsReturned": sum(comptes_pays.values()),
            "stationsAdded": ajouts,
            "stationsUpdated": actualisations,
            "stationsMissingFromSource": absents,
            "duplicatesSkipped": doublons,
            "catalogueStations": len(catalogue),
            "catalogueCountries": len({r.get("pays") for r in catalogue}),
        }
        ecrire_atomiquement(MANIFEST, manifeste)

    print(("Simulation — " if args.dry_run else "Synchronisation — ") +
          f"{ajouts} ajoutées, {actualisations} actualisées, {absents} absentes de la source, "
          f"{doublons} doublons ignorés. Total : {len(catalogue)} radios dans {len({r.get('pays') for r in catalogue})} pays.")
    print(f"Pays interrogés : {len(pays_ok)}/{len(PAYS_AFRICAINS)} ; radios reçues : {sum(comptes_pays.values())}.")
    if indisponibles:
        print("Pays à réessayer : " + ", ".join(indisponibles))
    print(f"Flux vérifiés reçus : {len(flux_verifies)} ; {verified_added} ajoutés, {verified_updated} actualisés, {verified_duplicates} doublons ignorés.")
    if pays_verifies_indisponibles:
        print("Pays de la source complémentaire à réessayer : " + ", ".join(pays_verifies_indisponibles))
    print(f"IPRD : {iprd_returned} fiches reçues ; {iprd_added} ajoutées, {iprd_updated} actualisées, {iprd_duplicates} doublons ignorés.")
    if iprd_failed:
        print("Pays IPRD à réessayer : " + ", ".join(iprd_failed))
    if erreur_index_verifies:
        print("Index de la source complémentaire indisponible : " + erreur_index_verifies)
    print(f"Sauti : {sum(len(rows) for rows in sauti_resultats.values())} fiches reçues ; {len(sauti_matched)} correspondances uniques enrichies, sans nouvelle URL de flux ajoutée.")
    if sauti_index_error:
        print("Index pays Sauti indisponible : " + sauti_index_error)
    if sauti_failed:
        print("Pays Sauti à réessayer : " + ", ".join(sauti_failed))


if __name__ == "__main__":
    main()
