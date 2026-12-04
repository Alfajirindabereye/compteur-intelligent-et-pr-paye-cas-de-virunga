"""Sauvegarde et restauration de la base de données et des pièces jointes.

Une sauvegarde est un dossier ``vse-AAAAMMJJ-HHMMSS`` qui contient :

- ``db.sqlite3.gz`` (SQLite, copie cohérente par l'API de sauvegarde de SQLite, même
  pendant que le serveur écrit) ou ``db.dump`` (PostgreSQL, ``pg_dump --format=custom``) ;
- ``media.tar.gz`` : pièces jointes des revendeurs (documents de commerce, photos) ;
- ``manifest.json`` : date, moteur, dernière migration, nombre de lignes par table et
  empreinte SHA-256 de chaque fichier (contrôlée avant toute restauration).

Chaque copie est VÉRIFIÉE juste après sa création (``PRAGMA integrity_check`` ou
``pg_restore --list``) : une sauvegarde illisible est signalée tout de suite, pas le
jour où l'on en a besoin. Les plus anciennes sont supprimées au-delà de ``keep``.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

PREFIX = "vse-"
MANIFEST = "manifest.json"


class BackupError(Exception):
    pass


def default_backup_dir() -> Path:
    return Path(os.getenv("BACKUP_DIR") or Path(settings.BASE_DIR) / "var" / "backups")


def default_keep() -> int:
    return int(os.getenv("BACKUP_KEEP", "14"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def table_counts(tables=None) -> dict[str, int]:
    """Nombre de lignes par table (contrôle de cohérence après restauration).

    Par défaut : les tables de l'application. En SQL direct, pour pouvoir compter les
    tables d'une sauvegarde plus ancienne que le code actuel.
    """
    if tables is None:
        tables = app_tables()
    counts = {}
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(f"SELECT COUNT(*) FROM {connection.ops.quote_name(table)}")
            counts[table] = cursor.fetchone()[0]
    return counts


def app_tables() -> list[str]:
    return [model._meta.db_table for model in apps.get_app_config("energy").get_models()]


def last_migration() -> str:
    row = MigrationRecorder.Migration.objects.filter(app="energy").order_by("-applied", "-id").first()
    return row.name if row else ""


def engine() -> str:
    vendor = connection.vendor
    if vendor not in ("sqlite", "postgresql"):
        raise BackupError(f"Moteur non pris en charge : {vendor}")
    return vendor


# ---------------------------------------------------------------------------
# SQLite
# ---------------------------------------------------------------------------
def _sqlite_check(path: Path) -> None:
    # closing() : « with sqlite3.connect() » seul valide la transaction mais ne ferme pas
    # la connexion (le fichier resterait verrouillé sous Windows).
    with closing(sqlite3.connect(path)) as db:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise BackupError(f"Copie SQLite corrompue : {result}")
        if not db.execute("SELECT count(*) FROM django_migrations").fetchone()[0]:
            raise BackupError("Copie SQLite vide (aucune migration enregistrée).")


def _sqlite_snapshot_facts(path: Path) -> tuple[dict, str]:
    """Nombres de lignes et dernière migration lus DANS la copie (et non dans la base vivante)."""
    with closing(sqlite3.connect(path)) as db:
        counts = {table: db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in app_tables()}
        row = db.execute("SELECT name FROM django_migrations WHERE app = 'energy' ORDER BY applied DESC, id DESC LIMIT 1").fetchone()
    return counts, row[0] if row else ""


def _sqlite_backup(target: Path) -> tuple[Path, dict, str]:
    connection.ensure_connection()
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "db.sqlite3"
        destination = sqlite3.connect(raw)
        try:
            # API de sauvegarde en ligne : copie cohérente page par page, sans arrêter le serveur.
            connection.connection.backup(destination)
        finally:
            destination.close()
        _sqlite_check(raw)
        counts, migration = _sqlite_snapshot_facts(raw)
        archive = target / "db.sqlite3.gz"
        with raw.open("rb") as source, gzip.open(archive, "wb", compresslevel=6) as packed:
            shutil.copyfileobj(source, packed)
    return archive, counts, migration


def _sqlite_restore(archive: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "db.sqlite3"
        with gzip.open(archive, "rb") as packed, raw.open("wb") as out:
            shutil.copyfileobj(packed, out)
        _sqlite_check(raw)
        connection.ensure_connection()
        source = sqlite3.connect(raw)
        try:
            # Copie dans la base ouverte (journal WAL compris) : pas de remplacement de fichier.
            source.backup(connection.connection)
        finally:
            source.close()


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------
def _pg_env() -> tuple[list[str], dict]:
    conf = connection.settings_dict
    args = ["--host", str(conf["HOST"] or "localhost"), "--port", str(conf["PORT"] or 5432),
            "--username", conf["USER"], "--dbname", conf["NAME"]]
    return args, {**os.environ, "PGPASSWORD": conf["PASSWORD"] or ""}


def _run(command: list[str], env: dict) -> None:
    if shutil.which(command[0]) is None:
        raise BackupError(f"« {command[0]} » est introuvable : installez le client PostgreSQL de la même version que le serveur.")
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise BackupError(f"{command[0]} a échoué : {result.stderr.strip()[:500]}")


def _pg_backup(target: Path) -> tuple[Path, dict, str]:
    """pg_dump et comptage des lignes sur le MÊME instantané (snapshot exporté) : les nombres
    du manifeste correspondent exactement au contenu du fichier, même si le serveur écrit."""
    args, env = _pg_env()
    dump = target / "db.dump"
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("SELECT pg_export_snapshot()")
            snapshot = cursor.fetchone()[0]
        counts, migration = table_counts(), last_migration()
        _run(["pg_dump", "--format=custom", "--no-owner", f"--snapshot={snapshot}", "--file", str(dump), *args], env)
    _run(["pg_restore", "--list", str(dump)], env)  # lisibilité du fichier
    return dump, counts, migration


def _pg_restore(dump: Path) -> None:
    args, env = _pg_env()
    connection.close()
    _run(["pg_restore", "--clean", "--if-exists", "--no-owner", "--single-transaction", *args, str(dump)], env)


# ---------------------------------------------------------------------------
# Pièces jointes
# ---------------------------------------------------------------------------
def _media_backup(target: Path) -> Path | None:
    media = Path(settings.MEDIA_ROOT)
    if not media.is_dir() or not any(media.rglob("*")):
        return None
    archive = target / "media.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(media, arcname="media")
    return archive


def _media_restore(archive: Path) -> None:
    media = Path(settings.MEDIA_ROOT)
    media.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar, tempfile.TemporaryDirectory() as tmp:
        tar.extractall(tmp, filter="data")  # refuse chemins absolus, « .. » et liens dangereux
        source = Path(tmp) / "media"
        if source.is_dir():
            shutil.copytree(source, media, dirs_exist_ok=True)


# ---------------------------------------------------------------------------
# Points d'entrée
# ---------------------------------------------------------------------------
@dataclass
class BackupResult:
    path: Path
    manifest: dict
    removed: list[Path]


def create_backup(directory: Path | None = None, keep: int | None = None, with_media: bool = True) -> BackupResult:
    directory = Path(directory or default_backup_dir())
    keep = default_keep() if keep is None else keep
    if keep < 1:
        raise BackupError("keep doit valoir au moins 1.")
    vendor = engine()
    directory.mkdir(parents=True, exist_ok=True)
    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    target = directory / f"{PREFIX}{stamp}"
    suffix = 1
    while target.exists():
        suffix += 1
        target = directory / f"{PREFIX}{stamp}-{suffix}"
    partial = directory / f".{target.name}.partiel"
    partial.mkdir()
    try:
        database, counts, migration = _sqlite_backup(partial) if vendor == "sqlite" else _pg_backup(partial)
        files = [database]
        media = _media_backup(partial) if with_media else None
        if media:
            files.append(media)
        manifest = {
            "created_at": timezone.now().isoformat(),
            "engine": vendor,
            "last_migration": migration,
            "tables": counts,
            "files": {file.name: sha256(file) for file in files},
        }
        (partial / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        partial.rename(target)  # une sauvegarde n'apparaît que complète
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return BackupResult(target, manifest, rotate(directory, keep))


def list_backups(directory: Path | None = None) -> list[Path]:
    directory = Path(directory or default_backup_dir())
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_dir() and p.name.startswith(PREFIX) and (p / MANIFEST).exists())


def rotate(directory: Path, keep: int) -> list[Path]:
    backups = list_backups(directory)
    removed = backups[:-keep] if len(backups) > keep else []
    for old in removed:
        shutil.rmtree(old)
    return removed


def read_manifest(backup: Path) -> dict:
    manifest_path = Path(backup) / MANIFEST
    if not manifest_path.exists():
        raise BackupError(f"{backup} n'est pas une sauvegarde (manifest.json absent).")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        file = Path(backup) / name
        if not file.exists() or sha256(file) != expected:
            raise BackupError(f"Fichier {name} absent ou modifié depuis la sauvegarde (empreinte différente).")
    return manifest


def restore_backup(backup: Path, with_media: bool = True) -> dict:
    """Restaure une sauvegarde vérifiée (empreintes) dans la base configurée."""
    backup = Path(backup)
    manifest = read_manifest(backup)
    vendor = engine()
    if manifest["engine"] != vendor:
        raise BackupError(f"Sauvegarde {manifest['engine']} : impossible de la restaurer dans une base {vendor}.")
    if vendor == "sqlite":
        _sqlite_restore(backup / "db.sqlite3.gz")
    else:
        _pg_restore(backup / "db.dump")
    if with_media and (backup / "media.tar.gz").exists():
        _media_restore(backup / "media.tar.gz")
    counts = table_counts(manifest["tables"])
    differences = {table: (expected, counts.get(table)) for table, expected in manifest["tables"].items()
                   if counts.get(table) != expected}
    if differences:
        raise BackupError(f"Restauration incomplète, nombres de lignes différents : {differences}")
    return manifest
