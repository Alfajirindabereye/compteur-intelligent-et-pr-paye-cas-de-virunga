"""Sauvegarde vérifiée de la base et des pièces jointes, avec rotation.

    python manage.py backup_db                      # dans BACKUP_DIR (défaut backend/var/backups)
    python manage.py backup_db --keep 30            # garder les 30 dernières
    python manage.py backup_db --list               # sauvegardes disponibles

À planifier une fois par jour (Planificateur de tâches Windows, cron, ou le service
« backup » de docker-compose en production). Voir README, section « Sauvegardes ».
"""
from django.core.management.base import BaseCommand, CommandError

from energy.backups import BackupError, create_backup, default_backup_dir, default_keep, list_backups, read_manifest


class Command(BaseCommand):
    help = "Sauvegarde vérifiée de la base de données et des pièces jointes (rotation des anciennes)."

    def add_arguments(self, parser):
        parser.add_argument("--dir", help="Dossier des sauvegardes (défaut : BACKUP_DIR ou backend/var/backups).")
        parser.add_argument("--keep", type=int, help="Nombre de sauvegardes conservées (défaut : BACKUP_KEEP ou 14).")
        parser.add_argument("--no-media", action="store_true", help="Ne pas inclure les pièces jointes.")
        parser.add_argument("--list", action="store_true", help="Lister les sauvegardes existantes.")

    def handle(self, *args, **options):
        directory = options["dir"] or default_backup_dir()
        if options["list"]:
            backups = list_backups(directory)
            if not backups:
                self.stdout.write(f"Aucune sauvegarde dans {directory}.")
            for backup in backups:
                try:
                    manifest = read_manifest(backup)
                    rows = sum(manifest["tables"].values())
                    self.stdout.write(f"{backup.name}  {manifest['engine']}  migration {manifest['last_migration']}  {rows} lignes  intègre")
                except BackupError as exc:
                    self.stdout.write(self.style.ERROR(f"{backup.name}  ALTÉRÉE : {exc}"))
            return
        try:
            result = create_backup(directory, options["keep"] if options["keep"] is not None else default_keep(),
                                   with_media=not options["no_media"])
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        rows = sum(result.manifest["tables"].values())
        self.stdout.write(self.style.SUCCESS(
            f"Sauvegarde vérifiée : {result.path} ({', '.join(result.manifest['files'])} ; {rows} lignes)."))
        for old in result.removed:
            self.stdout.write(f"Ancienne sauvegarde supprimée : {old.name}")
