"""Restaure une sauvegarde créée par ``backup_db``.

    python manage.py restore_db --from backend/var/backups/vse-20261203-020000            # vérifie seulement
    python manage.py restore_db --from backend/var/backups/vse-20261203-020000 --confirm  # restaure

Avant d'écraser quoi que ce soit, la commande contrôle les empreintes de la sauvegarde
puis sauvegarde l'état ACTUEL (retour arrière possible). Arrêter le serveur et le
simulateur pendant la restauration, puis lancer ``manage.py migrate`` si la sauvegarde
est plus ancienne que le code.
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from energy.backups import BackupError, create_backup, read_manifest, restore_backup


class Command(BaseCommand):
    help = "Restaure la base de données (et les pièces jointes) depuis une sauvegarde vérifiée."

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="source", required=True, help="Dossier de la sauvegarde (vse-AAAAMMJJ-HHMMSS).")
        parser.add_argument("--confirm", action="store_true", help="Effectuer réellement la restauration.")
        parser.add_argument("--no-media", action="store_true", help="Ne pas restaurer les pièces jointes.")

    def handle(self, *args, **options):
        source = Path(options["source"])
        try:
            manifest = read_manifest(source)
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        rows = sum(manifest["tables"].values())
        self.stdout.write(f"Sauvegarde {source.name} intègre : {manifest['engine']}, {rows} lignes, "
                          f"migration {manifest['last_migration']}, créée le {manifest['created_at']}.")
        if not options["confirm"]:
            self.stdout.write(self.style.WARNING("Aucune modification : relancez avec --confirm pour restaurer."))
            return
        try:
            safety = create_backup(source.parent, keep=10_000, with_media=not options["no_media"])
            self.stdout.write(f"État actuel sauvegardé avant restauration : {safety.path}")
            restore_backup(source, with_media=not options["no_media"])
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Restauration terminée et contrôlée ({rows} lignes)."))
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            self.stdout.write(self.style.WARNING(
                "La sauvegarde est plus ancienne que le code : lancez « manage.py migrate »."))
