#!/usr/bin/env python3
"""Réinitialise le mot de passe d'un administrateur TraceSon oublié.

Arrêtez d'abord le serveur, puis lancez :
  python3 outils/recuperer_admin.py "Nom de l'administrateur"
"""
import argparse
import base64
import getpass
import hashlib
import os
import secrets
import socket
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "donnees"
BASE = DATA / "traceson.db"
BACKUPS = DATA / "sauvegardes"
ITERATIONS = 150_000


def copier_base(source_path, destination_path):
    temporary = Path(str(destination_path) + ".tmp")
    source = target = None
    try:
        source = sqlite3.connect(str(source_path), timeout=30)
        target = sqlite3.connect(str(temporary), timeout=30)
        source.backup(target, pages=128, sleep=0.05)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("la copie de sauvegarde est invalide")
        target.commit()
        target.close(); target = None
        source.close(); source = None
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination_path)
    except Exception:
        if target:
            target.close()
        if source:
            source.close()
        if temporary.exists():
            temporary.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nom", help="nom du compte administrateur à récupérer")
    parser.add_argument("--port", type=int, default=8765, help="port habituel du serveur (défaut : 8765)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port incorrect")
    if not BASE.is_file():
        parser.error("base TraceSon introuvable : " + str(BASE))
    try:
        with socket.create_connection(("127.0.0.1", args.port), timeout=0.3):
            parser.error("TraceSon semble actif : arrêtez le serveur avant la récupération")
    except ConnectionRefusedError:
        pass
    except OSError as error:
        parser.error("impossible de vérifier l'arrêt du serveur : " + str(error))

    password = getpass.getpass("Nouveau mot de passe temporaire (8 caractères minimum) : ")
    confirmation = getpass.getpass("Confirmez le mot de passe : ")
    if len(password) < 8:
        parser.error("le mot de passe doit avoir au moins 8 caractères")
    if password != confirmation:
        parser.error("les deux mots de passe ne correspondent pas")

    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    BACKUPS.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    os.chmod(BACKUPS, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime()) + "-%03d" % int((time.time() % 1) * 1000)
    backup = BACKUPS / ("avant-reinitialisation-admin-" + stamp + ".db")
    try:
        copier_base(BASE, backup)
        connection = sqlite3.connect(str(BASE), timeout=30)
        try:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "users" not in tables:
                raise ValueError("table des comptes absente")
            matches = list(connection.execute(
                "SELECT id, nom FROM users WHERE role='admin' AND disabled=0 AND lower(nom)=lower(?)",
                (args.nom.strip(),),
            ))
            if len(matches) != 1:
                raise ValueError("aucun compte administrateur actif unique ne correspond à ce nom")
            salt = secrets.token_bytes(16)
            password_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE users SET salt=?, hash=?, must_change=1 WHERE id=?",
                (base64.b64encode(salt).decode("ascii"), base64.b64encode(password_hash).decode("ascii"), matches[0][0]),
            )
            connection.commit()
        finally:
            connection.close()
        os.chmod(BASE, 0o600)
    except Exception as error:
        parser.error("récupération impossible : " + str(error) + ". La sauvegarde de précaution est " + str(backup))
    print("Mot de passe réinitialisé pour " + matches[0][1] + ".")
    print("Au prochain accès, TraceSon demandera de choisir un nouveau mot de passe.")
    print("Sauvegarde de précaution : " + str(backup))
    print("Relancez TraceSon avec ./lancer.sh.")


if __name__ == "__main__":
    main()
