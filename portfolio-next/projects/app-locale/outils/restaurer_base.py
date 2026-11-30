#!/usr/bin/env python3
"""Restaure une sauvegarde TraceSon après avoir arrêté le serveur.

Usage : python3 outils/restaurer_base.py donnees/sauvegardes/traceson-AAAAMMJJ-HHMMSS.db
"""
import argparse
import os
import socket
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "donnees"
BASE = DATA / "traceson.db"
BACKUPS = DATA / "sauvegardes"


def verifier(path):
    db = sqlite3.connect(str(path), timeout=30)
    try:
        check = db.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        db.close()
    required = {"users", "data_items", "data_meta"}
    if check != "ok" or not required.issubset(tables):
        raise ValueError("fichier invalide ou incompatible avec cette version de TraceSon")


def copier(source_path, destination_path):
    temporary = Path(str(destination_path) + ".tmp")
    source = target = None
    try:
        try:
            source = sqlite3.connect(str(source_path), timeout=30)
            target = sqlite3.connect(str(temporary), timeout=30)
            source.backup(target, pages=128, sleep=0.05)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("copie SQLite invalide")
            target.commit()
        finally:
            if target:
                target.close()
            if source:
                source.close()
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination_path)
    except Exception:
        if temporary.exists():
            temporary.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sauvegarde", type=Path)
    parser.add_argument("--port", type=int, default=8765, help="port TraceSon (défaut : 8765)")
    args = parser.parse_args()
    if args.port < 1 or args.port > 65535:
        parser.error("port incorrect")
    source = args.sauvegarde.expanduser().resolve()
    if not source.is_file():
        parser.error("fichier de sauvegarde introuvable")
    try:
        with socket.create_connection(("127.0.0.1", args.port), timeout=0.3):
            parser.error("TraceSon semble encore actif : arrêtez le serveur avant la restauration")
    except ConnectionRefusedError:
        pass
    except OSError as e:
        parser.error("impossible de vérifier l'arrêt du serveur : " + str(e))

    try:
        verifier(source)
    except (sqlite3.Error, ValueError) as e:
        parser.error("sauvegarde refusée : " + str(e))

    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    BACKUPS.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    os.chmod(BACKUPS, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    temporary = DATA / "traceson-restauration.tmp"
    try:
        copier(source, temporary)
        verifier(temporary)
        if BASE.exists():
            before = BACKUPS / ("avant-restauration-" + stamp + ".db")
            copier(BASE, before)
            os.chmod(before, 0o600)
        os.chmod(temporary, 0o600)
        os.replace(temporary, BASE)
        os.chmod(BASE, 0o600)
    finally:
        if temporary.exists():
            temporary.unlink()
    print("Restauration terminée. Relancez TraceSon avec ./lancer.sh.")


if __name__ == "__main__":
    main()
