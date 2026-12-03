"""Le PIN numérique est remplacé par un code secret de 8 caractères.

Les colonnes sont renommées (les empreintes existantes restent valables : un
ancien PIN haché permet encore de se connecter, mais tout NOUVEAU code doit
respecter la règle lettres + chiffres + signe).
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("energy", "0011_fix_demo_meter_code"),
    ]

    operations = [
        migrations.RenameField("subscriber", "pin_hash", "secret_hash"),
        migrations.RenameField("subscriber", "failed_pin_attempts", "failed_secret_attempts"),
        migrations.RenameField("subscriber", "pin_locked_until", "secret_locked_until"),
    ]
